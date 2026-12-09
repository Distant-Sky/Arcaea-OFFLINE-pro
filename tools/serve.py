#!/usr/bin/env python3
"""本地预览服务（静态文件 + 少量本地动作 API）。

除了提供网页，还提供两个本地动作接口，供网页在浏览器做不到的时候回调：
    POST /__local/fetch-cn   用本地脚本抓国服成绩并生成数据
    POST /__local/fetch-global  同上，国际服
    GET  /__local/ping       健康检查（网页用来判断「有没有本地服务」）

为什么需要它们：浏览器跨域策略不让网页自己调 arcaea.xd.cn 换会话，
扫码拿到 kid/macKey 之后，把这两个值交给本地服务，由本地 Python 完成
「换会话 → 拉全部成绩 → 写数据文件」，网页再重新检测即可。

安全：只监听 127.0.0.1，且只接受本站发起的请求（校验 Origin）。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import http.server
import socketserver

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765


def overlay_root():
    """增量更新目录（exe 旁边的 data_extra），没有就返回 None。

    程序优先从这里读文件，实现了「新歌数据/封面只下载变化部分」，
    exe 本体完全不用改。
    """
    base = os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, 'frozen', False) else __file__))
    # serve.py 可能被当独立脚本跑，此时 exe 目录是它的上上级
    if not getattr(sys, 'frozen', False):
        base = ROOT
    cand = os.path.join(base, 'data_extra')
    return cand if os.path.isdir(cand) else None


OVERLAY = overlay_root()


def resolve_asset(rel):
    """把请求的相对路径映射到真实文件：外部增量目录优先，再退回内置。"""
    rel = rel.lstrip('/').replace('/', os.sep)
    # 防路径穿越
    norm = os.path.normpath(rel)
    if norm.startswith('..') or os.path.isabs(norm):
        return None
    if OVERLAY:
        p = os.path.join(OVERLAY, norm)
        if os.path.isfile(p):
            return p
    p = os.path.join(ROOT, norm)
    if os.path.isfile(p):
        return p
    return None


# ---------------------------------------------------------------
# 异步抓取任务
#   抓取要串几十上百次请求，同步等待会让浏览器的 fetch 先超时，
#   网页那边就误以为「本地服务没启动」。改成后台线程跑 + 轮询进度。
# ---------------------------------------------------------------
_JOBS = {}
_JOBS_LOCK = threading.Lock()
_JOB_SEQ = 0


def _start_fetch_job(server, args, extra_env):
    """启动一个后台抓取任务，立刻返回任务信息。"""
    global _JOB_SEQ
    with _JOBS_LOCK:
        _JOB_SEQ += 1
        jid = 'job%d' % _JOB_SEQ
        job = {
            'id': jid,
            'state': 'running',      # running / done / failed
            'stage': 'fetch',
            'server': server,        # 页面刷新后靠它决定进度条挂哪个栏
            'log': '',
            'error': '',
            'progress': None,        # {done, total, note}
            'started': time.time(),
        }
        _JOBS[jid] = job
        # 只保留最近 20 个，避免无限增长
        for k in list(_JOBS)[:-20]:
            _JOBS.pop(k, None)

    def worker():
        saved = dict(os.environ)
        try:
            os.environ.update(extra_env)
            # 服务进程没有控制台，不能卡在「是否提权」的 input() 上
            os.environ['ARCACA_CN_NO_ASK'] = '1'
            ok1, tail1 = run_tool('fetch_official_scores.py', *args, timeout=600, job=job)
            if not ok1:
                job['state'] = 'failed'
                job['stage'] = 'fetch'
                job['log'] = tail1
                lines = (tail1 or '').strip().splitlines()
                job['error'] = lines[-1] if lines else '抓取失败'
                return
            job['stage'] = 'build'
            job['progress'] = None
            job['log'] = '正在整理成绩数据…'
            ok2, tail2 = run_tool('build_official_player.py', *args, timeout=180,
                                  job=job)
            if not ok2:
                job['state'] = 'failed'
                job['stage'] = 'build'
                job['log'] = tail2
                lines = (tail2 or '').strip().splitlines()
                job['error'] = lines[-1] if lines else '转换失败'
                return
            job['state'] = 'done'
            job['stage'] = 'done'
            job['log'] = (tail1 or '')[-800:]
        except Exception as e:
            job['state'] = 'failed'
            job['error'] = '%s: %s' % (type(e).__name__, e)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    threading.Thread(target=worker, daemon=True, name='fetch-%s' % jid).start()
    return job


class LoginError(Exception):
    """国际服登录失败（凭据不对、账号没开通 Online 等），消息可直接展示给用户。"""


def lowiro_login(account, password, timeout=25):
    """用 Arcaea Online 的账号密码登录，返回可直接用于抓取的 Cookie 串。

    走的是官网前端自己在用的接口：
        POST https://webapi.lowiro.com/auth/login
        body {"email": <账号>, "password": <密码>}
    账号可以填邮箱、用户名或用户 ID，接口本身都认。

    成功时服务端通过 Set-Cookie 下发会话（sid），本站只需要那个值。
    密码用完即弃：不写盘、不进日志、不留在任何变量之外。
    """
    if not account or not password:
        raise LoginError('请把账号和密码都填上')

    payload = json.dumps({'email': account, 'password': password}).encode('utf-8')
    req = urllib.request.Request(
        'https://webapi.lowiro.com/auth/login',
        data=payload, method='POST',
        headers={
            'User-Agent': UA,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Origin': 'https://arcaea.lowiro.com',
            'Referer': 'https://arcaea.lowiro.com/zh/login',
        })

    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw_cookies = r.headers.get_all('Set-Cookie') or []
            body = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        raw = ''
        try:
            raw = e.read().decode('utf-8', 'replace')
        except Exception:
            pass
        if e.code in (401, 403):
            # 官方对「账号或密码不对」也回 403 + error_code 104
            raise LoginError(_aol_error_text(_error_code_of(raw) or 104))
        if e.code == 429:
            raise LoginError('尝试太频繁，请等一会儿再试。')
        raise LoginError(f'官方登录接口返回 HTTP {e.code}，请稍后再试。（{raw[:80]}）')
    except Exception as e:
        raise LoginError(f'连不上官方登录接口：{type(e).__name__}') from e

    # 从 Set-Cookie 里挑出会话 cookie（通常叫 sid）
    jar = {}
    for line in raw_cookies:
        first = line.split(';', 1)[0]
        if '=' not in first:
            continue
        k, v = first.split('=', 1)
        k, v = k.strip(), v.strip()
        if k and v:
            jar[k] = v
    if not jar:
        raise LoginError('登录请求成功，但官方没有下发会话 cookie。'
                         '请改用「在浏览器打开官网」登录后再抓取。')

    cookie = '; '.join(f'{k}={v}' for k, v in jar.items())

    # 立刻验一下：账号是否已开通 Arcaea Online。
    # 只查 /user/me 不够 —— 没开通 Online 的账号也能读到自己资料，
    # 必须直接打成绩接口，才看得出「有没有权限看成绩」。
    _check_aol_access(cookie, timeout)
    return cookie


def _check_aol_access(cookie, timeout=25):
    """确认这个会话真能读成绩。没有 Arcaea Online 的账号会被官方拒绝。

    失败时抛 LoginError，消息直接给用户看。
    """
    url = ('https://webapi.lowiro.com/webapi/score/song/me/all?'
           'difficulty=2&page=1&sort=date&term=')
    try:
        req = urllib.request.Request(url, headers={
            'Cookie': cookie, 'User-Agent': UA,
            'Accept': 'application/json',
            'Referer': 'https://arcaea.lowiro.com/zh/profile/scores',
            'Origin': 'https://arcaea.lowiro.com'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode('utf-8', 'replace'))
    except urllib.error.HTTPError as e:
        body = ''
        try:
            body = e.read().decode('utf-8', 'replace')
        except Exception:
            pass
        if e.code in (401, 403):
            raise LoginError(
                '这个账号没有开通 Arcaea Online，无法读取成绩。')
        # 400 也要看具体错误码：未登录是 203、无 Online 是 1401
        code = _error_code_of(body)
        raise LoginError(_aol_error_text(code, e.code))
    except LoginError:
        raise
    except Exception as e:
        raise LoginError(f'验证成绩读取权限失败：{type(e).__name__}') from e

    # 官方有时回 200 但 success=false
    if not isinstance(d, dict):
        raise LoginError('官方返回的数据格式不对，请稍后再试。')
    if d.get('success') is False:
        raise LoginError(_aol_error_text(d.get('error_code'), None))
    val = d.get('value')
    if val is None:
        raise LoginError('官方没有返回成绩数据。'
                         '多半是这个账号没有开通 Arcaea Online。')


# 官方错误码 -> 能直接给用户看的话
_AOL_ERRORS = {
    1401: ('这个账号没有开通 Arcaea Online，读不到成绩。\n'
           '需要先在 arcaea.lowiro.com 购买/开通 Arcaea Online；\n'
           '或者改用「yurisaki 导出」这个免费的第三方方式导入。'),
    203: ('登录状态无效或已过期。请重新登录一次。'),
    104: ('账号或密码不正确。账号可填邮箱、用户名或用户 ID。'),
}


def _error_code_of(body_text):
    """从错误响应体里取出 error_code，取不到就返回 None。"""
    try:
        d = json.loads(body_text)
    except Exception:
        return None
    if isinstance(d, dict):
        v = d.get('error_code')
        if v is None:
            err = d.get('error')
            if isinstance(err, dict):
                v = err.get('message')
        try:
            return int(v) if v is not None else None
        except Exception:
            return None
    return None


def _aol_error_text(code, http_code=None):
    """把官方错误码翻成人话，并给出可执行的下一步。"""
    if code in _AOL_ERRORS:
        msg = _AOL_ERRORS[code]
        if code == 1401:
            msg += f'（错误码 {code}）'
        return msg
    if code is None:
        if http_code:
            return (f'读取成绩被拒绝（HTTP {http_code}）。\n'
                    '可能是账号没有开通 Arcaea Online，也可能只是官方接口临时出错，\n'
                    '可以稍后重试，或改用「yurisaki 导出」导入。')
        return ('读取不到成绩数据。\n'
                '请确认账号已开通 Arcaea Online，或改用「yurisaki 导出」导入。')
    return (f'读取成绩失败（错误码 {code}）。\n'
            '如果账号没有开通 Arcaea Online，请先开通；\n'
            '也可以改用「yurisaki 导出」这个免费的第三方方式导入。')


def run_tool(name, *args, timeout=900, job=None):
    """执行 tools 下的脚本，返回 (ok, 输出末尾)。

    job 给了就边跑边把输出读进 job['log']，并解析 @@PROGRESS@@ 行
    更新 job['progress']，网页就能看到实时进度而不是干等。
    """
    path = os.path.join(TOOLS, name)
    if not os.path.isfile(path):
        return False, f'脚本不存在: {name}'
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        p = subprocess.Popen([sys.executable, path, *args], cwd=TOOLS,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding='utf-8', errors='replace',
                             env=env, bufsize=1)
    except Exception as e:
        return False, str(e)

    lines = []
    deadline = time.time() + timeout
    try:
        for line in p.stdout:
            lines.append(line)
            if len(lines) > 400:
                del lines[:200]
            if job is not None:
                s = line.rstrip('\n')
                if s.startswith('@@PROGRESS@@'):
                    try:
                        job['progress'] = json.loads(s[len('@@PROGRESS@@'):])
                    except Exception:
                        pass
                elif s.strip():
                    job['log'] = s.strip()[:200]
                    # 普通日志也算一种进度：至少让用户看到程序在动
                    if not job.get('progress'):
                        job['progress'] = {'phase': s.strip()[:100]}
            if time.time() > deadline:
                p.kill()
                return False, '超时'
        p.wait(timeout=max(1, int(deadline - time.time())))
    except Exception as e:
        try:
            p.kill()
        except Exception:
            pass
        return False, str(e)

    text = ''.join(lines)
    tail = text[-1500:]
    return p.returncode == 0, tail


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        '.js': 'application/javascript; charset=utf-8',
        '.json': 'application/json; charset=utf-8',
        '.css': 'text/css; charset=utf-8',
        '.webp': 'image/webp',
        '.ttf': 'font/ttf',
        '.html': 'text/html; charset=utf-8',
    }

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()

    def log_message(self, fmt, *args):
        pass

    # ---------- 本地动作 API ----------
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.end_headers()

    def do_GET(self):
        if self.path == '/__local/ping':
            return self._json(200, {'ok': True, 'port': PORT})

        # 抓取任务进度查询：/__local/job?id=job1
        if self.path.startswith('/__local/job'):
            q = urllib.parse.urlsplit(self.path).query
            jid = (urllib.parse.parse_qs(q).get('id') or [''])[0]
            with _JOBS_LOCK:
                job = _JOBS.get(jid)
                if not jid:
                    # 没给 id：返回最近一个还在跑的任务
                    # （页面刷新后靠它重新接上进度）
                    running = [j for j in _JOBS.values() if j['state'] == 'running']
                    job = running[-1] if running else None
                snap = dict(job) if job else None
            if not snap:
                return self._json(404, {'ok': False, 'error': '任务不存在'})
            snap['ok'] = True
            snap['elapsed'] = round(time.time() - snap['started'], 1)
            return self._json(200, snap)

        # 静态资源：本增量目录（data_extra）里有的优先用外部的
        if OVERLAY:
            clean = urllib.parse.urlsplit(self.path).path
            if clean.startswith(('/data/', '/assets/')):
                hit = resolve_asset(urllib.parse.unquote(clean))
                if hit:
                    try:
                        size = os.path.getsize(hit)
                        self.send_response(200)
                        ctype = self.guess_type(hit)
                        self.send_header('Content-Type', ctype)
                        self.send_header('Content-Length', str(size))
                        self.end_headers()
                        with open(hit, 'rb') as f:
                            shutil.copyfileobj(f, self.wfile)
                        return
                    except OSError:
                        pass            # 读失败就退回内置资源

        return super().do_GET()

    def do_POST(self):
        path = self.path.split('?')[0]
        if path not in ('/__local/fetch-cn', '/__local/fetch-global',
                        '/__local/yurisaki'):
            return self._json(404, {'ok': False, 'error': 'unknown endpoint'})

        # 只接受本站页面发起（防其他网页偷偷调用）
        origin = self.headers.get('Origin') or ''
        if origin and ('127.0.0.1' not in origin and 'localhost' not in origin):
            return self._json(403, {'ok': False, 'error': 'bad origin'})

        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if n else b'{}'
        try:
            body = json.loads(raw.decode('utf-8') or '{}')
        except Exception:
            body = {}

        # ---- yurisaki 导出包代理 ----
        # 网页无法跨域拿 u.yurisaki.top 的文件，所以由本地服务代取，原样回传 zip。
        if path == '/__local/yurisaki':
            suffix = (body.get('suffix') or '').strip().strip('/')
            if not suffix:
                return self._json(400, {'ok': False, 'error': '缺少后缀'})
            # 只允许安全字符，避免被拼成任意 URL
            if not re.fullmatch(r'[A-Za-z0-9._\-]+', suffix):
                return self._json(400, {'ok': False, 'error': '后缀格式不合法'})
            url = f'https://u.yurisaki.top/{suffix}'
            try:
                req = urllib.request.Request(url, headers={'User-Agent': UA})
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = r.read()
                    ctype = r.headers.get('Content-Type', '')
            except Exception as e:
                return self._json(502, {'ok': False, 'error': f'下载失败：{e}'})
            if not data:
                return self._json(502, {'ok': False, 'error': '下载到空文件'})
            if data[:2] != b'PK' and b'<html' in data[:200].lower():
                return self._json(502, {'ok': False,
                                        'error': '返回的是网页而不是 zip（后缀可能已失效）'})
            self.send_response(200)
            self.send_header('Content-Type', 'application/zip')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(data)
            return

        server = 'cn' if path.endswith('cn') else 'global'
        # 网页扫完码可以带上 kid/macKey，交给脚本换会话
        args = ['--server', server]
        extra_env = {}
        kid = (body.get('kid') or '').strip()
        mac = (body.get('macKey') or body.get('mac_key') or '').strip()
        if kid:
            extra_env['XD_KID'] = kid
        if mac:
            extra_env['XD_MACKEY'] = mac

        # 国际服：网页填了邮箱/用户名 + 密码，由本地服务代登录换出会话 cookie。
        # 密码只在这次请求里用一次、立刻丢弃，不落盘、不写日志。
        if server == 'global':
            email = (body.get('email') or body.get('username') or '').strip()
            password = body.get('password') or ''
            if email or password:
                if not email or not password:
                    return self._json(400, {
                        'ok': False, 'stage': 'login',
                        'error': '请把账号和密码都填上'})
                try:
                    cookie = lowiro_login(email, password)
                except LoginError as e:
                    return self._json(401, {'ok': False, 'stage': 'login',
                                            'error': str(e)})
                if not cookie:
                    return self._json(500, {'ok': False, 'stage': 'login',
                                            'error': '登录成功但没拿到会话，请改用浏览器登录'})
                extra_env['LOWIRO_COOKIE'] = cookie

        # ★ 改成异步任务：抓取要翻几十上百页，同步等待会让浏览器
        #   fetch 超时（表现为「本地服务未启动」的假象）。
        #   这里立刻返回 job id，网页轮询 /__local/job 取进度。
        job = _start_fetch_job(server, args, extra_env)
        return self._json(202, {'ok': True, 'async': True, 'job': job['id'],
                                'stage': 'started'})


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """每个请求一个线程。

    必须用多线程：抓取任务在后台跑的同时，网页要不停轮询
    /__local/job 拿进度。单线程服务器（socketserver.TCPServer）
    同一时刻只能处理一个请求，轮询就会被卡住直到超时，
    页面于是报「进度查询中断」，看起来像是任务挂了。
    """
    daemon_threads = True
    allow_reuse_address = True


def main():
    socketserver.TCPServer.allow_reuse_address = True
    # allow_reuse_address 只管 TIME_WAIT；Windows 上还要设这个，
    # 否则刚关掉又启动时会报「端口已被占用」
    socketserver.TCPServer.daemon_threads = True
    try:
        httpd = ThreadingServer(('127.0.0.1', PORT), Handler)
    except OSError as e:
        print(f'端口 {PORT} 启动失败：{e}')
        print('可能是端口被占用，试试换一个：\n  查分站.exe --port 8080')
        raise
    url = f'http://127.0.0.1:{PORT}/'
    print(f'服务已启动：{url}', flush=True)
    print('按 Ctrl+C 停止', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
    except Exception as e:
        # 不让异常静默吞掉——否则用户只看到「服务已停止」却不知为何
        print(f'服务异常：{type(e).__name__}: {e}', flush=True)
        raise
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass


if __name__ == '__main__':
    main()