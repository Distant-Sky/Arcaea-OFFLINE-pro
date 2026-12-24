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
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import http.server
import socketserver

try:
    # 开发版调试日志；DEBUG 来自 tools/app_config.py，发布版由 build_exe 关闭。
    import debug_log
    from debug_log import debug
except Exception:           # 极端情况下不影响服务启动
    debug_log = None

    def debug(msg):
        pass

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 打包后 __file__ 在 PyInstaller 的临时解包目录（_MEIPASS），进程退出就删；
# 而抓取/转换脚本写出的成绩必须留在 exe 旁边，否则「抓取成功但看不到数据」。
#
# 所以两个概念要分开：
#   BUNDLE —— 只读资源（内置的 data/、js/、tools/），打包时在 _MEIPASS 里
#   ROOT   —— 可写数据（data/players 下的成绩），打包时在 exe 旁边
if getattr(sys, 'frozen', False):
    BUNDLE = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    BUNDLE = os.path.dirname(BUNDLE) if os.path.basename(BUNDLE) == 'tools' else BUNDLE
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE = ROOT
WRITE_ROOT = ROOT
TOOLS = os.path.join(BUNDLE, 'tools')
# 端口：直接跑 serve.py 时取第一个参数；被 start.py import 时 args 是启动器的
# 参数（--no-browser 之类），非数字就回退默认值，由 start.py 再覆盖 PORT。
_ARG = sys.argv[1] if len(sys.argv) > 1 else ''
PORT = int(_ARG) if _ARG.isdigit() else 27801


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
    """把请求的相对路径映射到真实文件：外部增量 > 可写目录 > 内置资源。

    ★ 顺序很重要：抓取出来的成绩写在 ROOT（exe 旁边），
      必须先于内置资源命中，否则永远显示 exe 打包时那份旧数据。
    """
    rel = rel.lstrip('/').replace('/', os.sep)
    # 防路径穿越
    norm = os.path.normpath(rel)
    if norm.startswith('..') or os.path.isabs(norm):
        return None
    if OVERLAY:
        p = os.path.join(OVERLAY, norm)
        if os.path.isfile(p):
            return p
    for base in (ROOT, BUNDLE):
        p = os.path.join(base, norm)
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

# 旧端口缓存迁移：浏览器按 origin（协议+域名+端口）隔离 localStorage。
# 换到 27801 后，旧 8000 下的成绩还在，但新页面读不到。
# 迁移时临时在 8000 起一个只读页面，让浏览器在自己对应的 origin 下读取后
# 通过 postMessage 交回新页面；读完立刻停掉，不长期占用 8000。
LEGACY_PORT = 8000
_LEGACY_SERVER = None
_LEGACY_TIMER = None
_LEGACY_LOCK = threading.Lock()


def _save_job_log(job, tail):
    """失败时把完整输出写到 exe 旁边的日志，方便排查。

    以前只把最后一行当错误展示，真正的原因（HTTP 码、哪一档没抓到）
    都被丢掉了，只能靠猜。
    """
    try:
        base = ROOT
        if getattr(sys, 'frozen', False):
            base = os.path.dirname(os.path.abspath(sys.executable))
        path = os.path.join(base, 'fetch-error.log')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('时间: %s\n' % time.strftime('%Y-%m-%d %H:%M:%S'))
            f.write('任务: %s  服务器: %s  阶段: %s\n\n'
                    % (job.get('id'), job.get('server'), job.get('stage')))
            f.write(tail or '')
        job['logfile'] = path
    except Exception:
        pass


def _pick_error(tail, fallback):
    """从输出里挑一句最能说明问题的话作为错误消息。

    ★ 不要取最后一条 ▶：抓取脚本的最后一两句是「或者…」「如果…」
      这类兜底建议，本身没有信息量，用户看到的就是「扫码过期，
      重扫一次」这种误导话术。要取的是倒数第二条这类真正的结论。
    """
    lines = [ln.strip() for ln in (tail or '').strip().splitlines() if ln.strip()]
    if not lines:
        return fallback

    # 1) count=0 / 抓取失败这类硬事实优先
    for ln in reversed(lines):
        if 'count=0' in ln or '抓到 0 条' in ln:
            return ln.lstrip('· ')
    # 2) HTTP 状态码、异常
    for ln in reversed(lines):
        if 'HTTP' in ln or 'Traceback' in ln or 'Error' in ln:
            return ln[:160]
    # 3) ▶ 结论行：跳过纯粹的「重扫一次」兜底话术
    arrow = [ln for ln in lines if ln.startswith('▶')]
    useful = [ln for ln in arrow
              if not any(k in ln for k in ('重新扫一次', '后重试'))]
    if useful:
        return useful[0].lstrip('▶ ').strip()
    # 4) 含错误关键词的
    keys = ('错误', '失败', '拒绝', '中断', '没有抓到', '无效', '过期', '超时')
    for ln in reversed(lines):
        if any(k in ln for k in keys):
            return ln
    return lines[-1]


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
    debug('job %s started server=%s' % (jid, server))

    def worker():
        saved = dict(os.environ)
        t0 = time.time()
        try:
            os.environ.update(extra_env)
            # 服务进程没有控制台，不能卡在「是否提权」的 input() 上
            os.environ['ARCACA_CN_NO_ASK'] = '1'
            ok1, tail1 = run_tool('fetch_official_scores.py', *args, timeout=600, job=job)
            if not ok1:
                job['state'] = 'failed'
                job['stage'] = 'fetch'
                job['log'] = tail1
                job['error'] = _pick_error(tail1, '抓取失败')
                debug('job %s failed stage=fetch elapsed=%.1fs error=%s'
                      % (jid, time.time() - t0, job['error'][:160]))
                _save_job_log(job, tail1)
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
                job['error'] = _pick_error(tail2, '转换失败')
                debug('job %s failed stage=build elapsed=%.1fs error=%s'
                      % (jid, time.time() - t0, job['error'][:160]))
                _save_job_log(job, (tail1 or '') + '\n\n===== build =====\n' + (tail2 or ''))
                return
            job['state'] = 'done'
            job['stage'] = 'done'
            job['log'] = (tail1 or '')[-800:]
            debug('job %s done elapsed=%.1fs' % (jid, time.time() - t0))
        except Exception as e:
            job['state'] = 'failed'
            job['error'] = '%s: %s' % (type(e).__name__, e)
            debug('job %s crashed elapsed=%.1fs error=%s: %s'
                  % (jid, time.time() - t0, type(e).__name__, e))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    threading.Thread(target=worker, daemon=True, name='fetch-%s' % jid).start()
    return job


class LoginError(Exception):
    """国际服登录失败（凭据不对、账号没开通 Online 等），消息可直接展示给用户。"""


def _looks_like_timeout(err):
    """判断 urllib 异常是不是「等满超时」。

    这类错误没必要原样重试 3 次：用户网络根本到不了官方接口时，
    重试只会把 90 秒的等待延长成更久，界面看起来像卡死。
    """
    reason = getattr(err, 'reason', err)
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return True
    if 'timed out' in str(reason).lower():
        return True
    return False


def lowiro_login(account, password, timeout=30):
    """用 Arcaea Online 的账号密码登录，返回可直接用于抓取的 Cookie 串。

    走的是官网前端自己在用的接口：
        POST https://webapi.lowiro.com/auth/login
        body {"email": <账号>, "password": <密码>}
    账号可以填邮箱、用户名或用户 ID，接口本身都认。

    ★ 国际服接口在海外，国内网络直连经常超时/URLError。
      这里对网络类错误自动重试 2 次，并把「超时 / 不可达 / DNS」区分开，
      让用户一眼看出是该换网络，还是账号问题。

    成功时服务端通过 Set-Cookie 下发会话（sid），本站只需要那个值。
    密码用完即弃：不写盘、不进日志、不留在任何变量之外。
    """
    if not account or not password:
        raise LoginError('请把账号和密码都填上')

    debug('AOL login begin timeout=%ss (account len=%d)' % (timeout, len(account)))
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

    raw_cookies = []
    body = ''
    last_net_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw_cookies = r.headers.get_all('Set-Cookie') or []
                body = r.read().decode('utf-8', 'replace')
            debug('AOL login HTTP 200 (attempt %d)' % (attempt + 1))
            break
        except urllib.error.HTTPError as e:
            raw = ''
            try:
                raw = e.read().decode('utf-8', 'replace')
            except Exception:
                pass
            debug('AOL login HTTP %s error_code=%s' % (e.code, _error_code_of(raw)))
            if e.code in (401, 403):
                # 官方对「账号或密码不对」也回 403 + error_code 104
                raise LoginError(_aol_error_text(_error_code_of(raw) or 104))
            if e.code == 429:
                raise LoginError('尝试太频繁，请等一会儿再试。')
            raise LoginError(f'官方登录接口返回 HTTP {e.code}，请稍后再试。（{raw[:80]}）')
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            last_net_err = e
            debug('AOL login network error (attempt %d): %s: %s'
                  % (attempt + 1, type(e).__name__, getattr(e, 'reason', e)))
            if _looks_like_timeout(e):
                debug('AOL login timeout; stop retrying so the UI can show the error')
                break
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            break
        except Exception as e:
            debug('AOL login unexpected error: %s: %s' % (type(e).__name__, e))
            raise LoginError(f'连不上官方登录接口：{type(e).__name__}: {e}') from e

    if last_net_err is not None:
        reason = getattr(last_net_err, 'reason', last_net_err)
        text = str(reason)
        debug('AOL login gave up after network errors: %s' % text[:200])
        if isinstance(reason, socket.timeout) or 'timed out' in text.lower():
            raise LoginError(
                '连接官方登录接口超时（国际服在海外，国内网络直连不稳定）。\n'
                '▶ 请检查网络，或开代理后重试；\n'
                '▶ 也可以改用「在浏览器打开官网」登录后读取浏览器登录状态。')
        raise LoginError(
            f'连不上官方登录接口：{text}\n'
            '▶ 请确认能访问 arcaea.lowiro.com 与 webapi.lowiro.com\n'
            '▶（国际服接口在海外，部分网络需要代理）')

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
    debug('AOL login got %d session cookie(s); checking score access' % len(jar))

    # 立刻验一下：账号是否已开通 Arcaea Online。
    # 只查 /user/me 不够 —— 没开通 Online 的账号也能读到自己资料，
    # 必须直接打成绩接口，才看得出「有没有权限看成绩」。
    _check_aol_access(cookie, timeout)
    debug('AOL login ok: session can read scores')
    return cookie


def _check_aol_access(cookie, timeout=30):
    """确认这个会话真能读成绩。没有 Arcaea Online 的账号会被官方拒绝。

    失败时抛 LoginError，消息直接给用户看。
    ★ 网络错误（URLError/超时）必须和「没开通 Online」区分开——
      之前统一报「验证成绩读取权限失败：URLError」，会让人误以为账号没会员。
    """
    url = ('https://webapi.lowiro.com/webapi/score/song/me/all?'
           'difficulty=2&page=1&sort=date&term=')
    d = None
    last_net_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                'Cookie': cookie, 'User-Agent': UA,
                'Accept': 'application/json',
                'Referer': 'https://arcaea.lowiro.com/zh/profile/scores',
                'Origin': 'https://arcaea.lowiro.com'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode('utf-8', 'replace'))
            break
        except urllib.error.HTTPError as e:
            body = ''
            try:
                body = e.read().decode('utf-8', 'replace')
            except Exception:
                pass
            debug('AOL access-check HTTP %s error_code=%s'
                  % (e.code, _error_code_of(body)))
            if e.code in (401, 403):
                raise LoginError(
                    '这个账号没有开通 Arcaea Online，无法读取成绩。')
            # 400 也要看具体错误码：未登录是 203、无 Online 是 1401
            code = _error_code_of(body)
            raise LoginError(_aol_error_text(code, e.code))
        except LoginError:
            raise
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
            last_net_err = e
            debug('AOL access-check network error (attempt %d): %s: %s'
                  % (attempt + 1, type(e).__name__, getattr(e, 'reason', e)))
            if _looks_like_timeout(e):
                break
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            break
        except Exception as e:
            debug('AOL access-check unexpected error: %s: %s'
                  % (type(e).__name__, e))
            raise LoginError(f'验证成绩读取权限失败：{type(e).__name__}: {e}') from e

    if last_net_err is not None:
        reason = getattr(last_net_err, 'reason', last_net_err)
        debug('AOL access-check gave up: %s' % str(reason)[:200])
        raise LoginError(
            f'无法验证成绩读取权限：网络连接失败（{str(reason)[:100]}）。\n'
            '  这是网络问题，不是账号权限问题。\n'
            '  ▶ 国际服接口在海外，国内直连不稳定，请检查网络或开代理后重试；\n'
            '  ▶ 也可以改用「在浏览器打开官网」登录后读取浏览器登录状态。')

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


class _JobWriter:
    """把子脚本的 print 输出接到 job 上，还原「边跑边报进度」。

    serve.py 原来靠读子进程 stdout 解析 @@PROGRESS@@；
    打包成 exe 后不能再用子进程（见 run_tool 的说明），
    改成在进程内重定向 stdout，逐行解析同样的协议。
    """

    def __init__(self, job, sink):
        self.job = job
        self.sink = sink          # 原来的 StringIO，最后仍要拿到完整输出
        self.buf = ''

    def write(self, s):
        self.sink.write(s)
        if not self.job:
            return len(s)
        self.buf += s
        while '\n' in self.buf:
            line, self.buf = self.buf.split('\n', 1)
            self._handle(line.rstrip('\r'))
        return len(s)

    def _handle(self, s):
        if s.startswith('@@PROGRESS@@'):
            try:
                self.job['progress'] = json.loads(s[len('@@PROGRESS@@'):])
            except Exception:
                pass
        elif s.strip():
            self.job['log'] = s.strip()[:200]
            if not self.job.get('progress'):
                self.job['progress'] = {'phase': s.strip()[:100]}

    def flush(self):
        if self.buf and self.job:
            self._handle(self.buf.rstrip('\r'))
            self.buf = ''

    def isatty(self):
        return False


def _run_in_process(name, args, timeout, job):
    """在进程内调用 tools/<name> 的 main()。

    打包成 exe 后 sys.executable 就是 exe 自己，拿它当解释器去跑 .py
    只会把脚本路径当参数传给启动器，argparse 直接退出（退出码 2），
    抓取永远跑不起来 —— 这正是「扫码后导入失败」的真因。
    所以打包环境下必须在进程内执行。

    返回 (成功?, 输出尾部)；无法进程内执行时返回 (None, '')，让调用方退回子进程。
    """
    import contextlib
    import importlib
    import io
    import threading
    import types

    mod_name = os.path.splitext(name)[0]
    if not mod_name.isidentifier():
        return None, ''
    script_path = os.path.join(TOOLS, name)
    if not os.path.isfile(script_path):
        return None, ''
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)

    sink = io.StringIO()
    saved_argv = sys.argv
    try:
        mod = importlib.import_module(mod_name)
        # 脚本用 __file__ 推 ROOT；打包后那是临时解包目录，
        # 成绩写进去会随进程退出丢失。统一纠正成可写目录。
        try:
            mod.__file__ = os.path.abspath(
                os.path.join(TOOLS, name))
        except Exception:
            pass
        for attr, value in (('HERE', os.path.abspath(TOOLS)),
                            ('ROOT', os.path.abspath(WRITE_ROOT)),
                            ('WRITE_ROOT', os.path.abspath(WRITE_ROOT)),
                            ('BUNDLE', os.path.abspath(BUNDLE))):
            if hasattr(mod, attr):
                try:
                    setattr(mod, attr, value)
                except Exception:
                    pass
        sys.argv = [name] + [str(a) for a in args]

        box = {'rc': None, 'error': None}

        def _worker():
            try:
                with contextlib.redirect_stdout(_JobWriter(job, sink)), \
                        contextlib.redirect_stderr(_JobWriter(job, sink)):
                    box['rc'] = mod.main()
            except SystemExit as e:
                # ★ SystemExit('错误消息') 的 code 是字符串，不是整数。
                #   旧代码把它当成 0（成功），于是「凭证无效」这种硬错误
                #   被吞掉，任务显示完成却一条数据都没有。
                code = e.code
                if isinstance(code, int):
                    box['rc'] = code
                elif code is None:
                    box['rc'] = 0
                else:
                    box['message'] = str(code)
                    box['rc'] = 1
            except BaseException as e:
                box['error'] = e

        th = threading.Thread(target=_worker, daemon=True, name='tool-%s' % mod_name)
        th.start()
        th.join(timeout)

        text = sink.getvalue()
        tail = '\n'.join(text.strip().splitlines()[-40:])[-6000:]

        if th.is_alive():
            return False, (tail + '\n' if tail else '') + '超时（%ds），已放弃' % timeout
        if box['error'] is not None:
            raise box['error']
        if box.get('message'):
            # SystemExit('原因')：把消息当作真正的失败原因交出去
            return False, (tail + '\n' if tail else '') + box['message']
        rc = box['rc']
        # 脚本约定用整数退出码，None 说明它没走到 return——不能当成功
        ok = (rc == 0)
        if rc is None and not tail.strip():
            return False, '脚本没有产生任何输出（可能在导入或初始化阶段就失败了）'
        return ok, tail
    except SystemExit as e:
        text = sink.getvalue()
        tail = '\n'.join(text.strip().splitlines()[-40:])[-6000:]
        code = getattr(e, 'code', 0)
        if isinstance(code, int):
            return code == 0, tail
        # 和上面 _worker 一样：字符串消息代表失败，别当成成功
        return False, (tail + '\n' if tail else '') + str(code)
    except Exception as e:
        text = sink.getvalue()
        tail = '\n'.join(text.strip().splitlines()[-40:])[-6000:]
        return False, (tail + '\n' if tail else '') + '%s: %s' % (type(e).__name__, e)
    finally:
        sys.argv = saved_argv


def run_tool(name, *args, timeout=900, job=None):
    """执行 tools 下的脚本，返回 (ok, 输出末尾)。

    job 给了就边跑边把输出读进 job['log']，并解析 @@PROGRESS@@ 行
    更新 job['progress']，网页就能看到实时进度而不是干等。
    """
    path = os.path.join(TOOLS, name)
    if not os.path.isfile(path):
        return False, f'脚本不存在: {name}'

    # ★ 打包成 exe 后 sys.executable 是 exe 自己，不能拿去当 Python 解释器。
    #   必须在进程内 import 并调用 main()，否则扫码后根本抓不到成绩。
    if getattr(sys, 'frozen', False):
        ok, out = _run_in_process(name, args, timeout, job)
        if ok is not None:
            return ok, out
        return False, ('打包环境下无法在进程内执行 %s，'
                       '且没有可用的 Python 解释器' % name)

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
    tail = text[-6000:]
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
        # 默认目录用 BUNDLE：内置的 js/、index.html 在那里。
        # data/players 下的成绩由 resolve_asset 先查 ROOT/OVERLAY。
        super().__init__(*a, directory=BUNDLE, **kw)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()

    def log_message(self, fmt, *args):
        pass

    def list_directory(self, path):
        """不要把 PyInstaller 的临时解包目录暴露成文件列表。

        SimpleHTTPRequestHandler 在找不到 index.html 时会退化成目录列表；
        这里直接 404，避免用户看到一堆 .pyd 内部文件。
        """
        self.send_error(404, 'Not Found')
        return None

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
            return self._json(200, {
                'ok': True, 'port': PORT,
                'debug': bool(getattr(debug_log, 'DEBUG', False))})

        path_only = urllib.parse.urlsplit(self.path).path
        if path_only == '/__local/legacy/start':
            ok, err = start_legacy_server()
            return self._json(200 if ok else 409,
                              {'ok': ok, 'port': LEGACY_PORT, 'error': err})
        if path_only == '/__local/legacy/stop':
            stop_legacy_server()
            return self._json(200, {'ok': True})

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

        # 静态资源：按「增量目录 > 可写目录 > 内置资源」的顺序找。
        # ★ 这里不能加 `if OVERLAY` 判断：普通安装没有 data_extra 目录，
        #   那样就会整段跳过，抓到的新成绩永远读不到（网页 404，
        #   界面上显示「读取数据失败」）。resolve_asset 内部已经会处理
        #   OVERLAY 为空的情况。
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

    def _handle_check_update(self):
        """快速检查更新：3 秒内两个源都无响应就返回 timeout。

        启动时 start.py 也有同样的 3 秒上限；这里再兜一层，
        给界面上的「检查更新」按钮用。"""
        box = {}

        def _run():
            try:
                sys.path.insert(0, TOOLS)
                import updater
                box['r'] = updater.check_updates()
            except BaseException as e:
                box['err'] = '%s: %s' % (type(e).__name__, e)

        th = threading.Thread(target=_run, daemon=True, name='web-update-check')
        th.start()
        th.join(3.0)
        if th.is_alive():
            return self._json(200, {
                'ok': False, 'timeout': True,
                'message': '3 秒内更新源都没有响应，请稍后再试'})

        r = box.get('r')
        if not r or not r.get('ok'):
            return self._json(200, {
                'ok': False,
                'error': (r or {}).get('error') or box.get('err') or '检查更新失败'})
        pending = r.get('pending') or []
        return self._json(200, {
            'ok': True,
            'hasUpdate': bool(r.get('exe_newer') or pending),
            'local': r.get('local_version') or '',
            'remote': r.get('remote_version') or '',
            'exeNewer': bool(r.get('exe_newer')),
            'pending': len(pending),
            'game': r.get('game_version') or '',
            'notes': (r.get('exe_notes') or '')[:400],
        })

    def _handle_apply_update(self):
        """下载并应用更新；整包更新时替换 exe 并自动重启。"""
        sys.path.insert(0, TOOLS)
        try:
            import updater
            import exe_upgrade
        except Exception as e:
            return self._json(500, {'ok': False, 'error': '更新模块不可用：%s' % e})
        try:
            r = updater.check_updates()
        except Exception as e:
            return self._json(502, {'ok': False, 'error': '检查失败：%s' % e})
        if not r or not r.get('ok'):
            return self._json(502, {
                'ok': False, 'error': (r or {}).get('error') or '检查更新失败'})

        pending = r.get('pending') or []
        if not r.get('exe_newer') and not pending:
            return self._json(404, {'ok': False, 'error': '当前已是最新版本'})

        # 情况一：只有资源变化 —— 覆盖进 overlay，刷新即可
        if not r.get('exe_newer'):
            try:
                n_ok, failed = updater.apply_updates(r)
            except Exception as e:
                return self._json(500, {'ok': False, 'error': '下载失败：%s' % e})
            if failed:
                return self._json(500, {
                    'ok': False,
                    'error': '有 %d 个文件下载失败：%s'
                             % (len(failed), (failed[0][1] or '')[:120])})
            return self._json(200, {
                'ok': True, 'restart': False,
                'message': '资源已更新（%d 个文件），刷新页面即可' % n_ok})

        # 情况二：整包 —— 下载 exe → 替换 → 重启
        dl = r.get('exe_download') or ''
        if not dl:
            return self._json(500, {'ok': False, 'error': '清单没有提供整包下载地址'})
        if exe_upgrade.current_exe() is None:
            return self._json(200, {
                'ok': False, 'manual': True,
                'message': '当前是源码运行，无法自动替换；请手动下载：%s'
                           % (r.get('exe_url') or '')})
        dest = os.path.join(exe_upgrade.exe_dir(), '_new_version.exe.pending')
        ok, info = exe_upgrade.download_exe(dl, dest, r.get('exe_sha256') or '')
        if not ok:
            return self._json(500, {'ok': False, 'error': '下载失败：%s' % info})
        started, msg = exe_upgrade.apply_exe_update(dest)
        if not started:
            return self._json(500, {'ok': False, 'error': '替换失败：%s' % msg})
        return self._json(200, {
            'ok': True, 'restart': True,
            'message': '新版本已下载，程序将在几秒后自动重启'})

    def do_POST(self):
        path = self.path.split('?')[0]
        if path not in ('/__local/fetch-cn', '/__local/fetch-global',
                        '/__local/yurisaki', '/__local/check_update',
                        '/__local/apply_update', '/__local/debug-log'):
            return self._json(404, {'ok': False, 'error': 'unknown endpoint'})

        # 只接受本站页面发起（防其他网页偷偷调用）
        origin = self.headers.get('Origin') or ''
        if origin and ('127.0.0.1' not in origin and 'localhost' not in origin):
            return self._json(403, {'ok': False, 'error': 'bad origin'})

        n = int(self.headers.get('Content-Length') or 0)
        # 只读合理大小的请求体；调试接口也不允许无限灌数据
        raw = self.rfile.read(min(n, 1024 * 1024)) if n else b'{}'
        try:
            body = json.loads(raw.decode('utf-8') or '{}')
        except Exception:
            body = {}

        # 开发版：浏览器关键步骤转发到终端，方便排查 AOL/轮询问题。
        # release 的 DEBUG=False 时这里直接 404，不会接收任何浏览器日志。
        if path == '/__local/debug-log':
            if not getattr(debug_log, 'DEBUG', False):
                return self._json(404, {'ok': False, 'error': 'debug disabled'})
            text = str(body.get('text') or '')[:500].replace('\r', ' ').replace('\n', ' | ')
            if text:
                debug('[browser] ' + text)
            return self._json(200, {'ok': True})

        debug('POST %s origin=%s keys=%s'
              % (path, origin or '-', ','.join(sorted(body.keys())) or '-'))

        # ---- 检查更新（3 秒上限，查不到就让前端稍后重试）----
        if path == '/__local/check_update':
            return self._handle_check_update()
        if path == '/__local/apply_update':
            return self._handle_apply_update()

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
            # u.yurisaki.top 偶尔会卡很久：重试一次，超时给足，失败时提示改用
            # 「浏览器打开下载页」手动下载，别让用户一直盯着超时。
            data = None
            last_err = None
            for attempt in range(2):
                try:
                    req = urllib.request.Request(url, headers={'User-Agent': UA})
                    with urllib.request.urlopen(req, timeout=45) as r:
                        data = r.read()
                        ctype = r.headers.get('Content-Type', '')
                    break
                except Exception as e:
                    last_err = e
                    if attempt == 0:
                        time.sleep(1.5)
            if data is None:
                return self._json(502, {
                    'ok': False,
                    'error': f'下载失败：{last_err}。'
                             '可以点「浏览器打开下载页」手动下载 zip，再「选择本地 zip / csv」导入'})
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

        # 兜底：网页里直接粘贴的浏览器 Cookie。
        # 扫码换来的会话服务端只给「账号」权限（成绩接口回 error_code 1401），
        # 浏览器里那份登录态才是能读成绩的，所以允许用户原样转过来。
        # 只在本机回环地址上接收，不落盘、不写日志。
        pasted = (body.get('cookie') or '').strip()
        if pasted:
            if pasted.lower().startswith('cookie:'):
                pasted = pasted.split(':', 1)[1].strip()
            extra_env['LOWIRO_COOKIE'] = ' '.join(pasted.split())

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
                debug('AOL login request: email_len=%d has_password=%s'
                      % (len(email), bool(password)))
                t_login = time.time()
                try:
                    cookie = lowiro_login(email, password)
                except LoginError as e:
                    debug('AOL login failed elapsed=%.1fs error=%s'
                          % (time.time() - t_login, str(e)[:240]))
                    return self._json(401, {'ok': False, 'stage': 'login',
                                            'error': str(e)})
                if not cookie:
                    debug('AOL login returned no cookie after %.1fs'
                          % (time.time() - t_login))
                    return self._json(500, {'ok': False, 'stage': 'login',
                                            'error': '登录成功但没拿到会话，请改用浏览器登录'})
                debug('AOL login success elapsed=%.1fs; starting fetch job'
                      % (time.time() - t_login))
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


# 迁移页只做一件事：在旧 origin（localhost/127.0.0.1:8000）下读取 localStorage，
# 再通过 postMessage 交回新页面。页面不联网、不引外部脚本。
LEGACY_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Arcaea 旧缓存迁移</title>
<style>
  body { font: 15px/1.7 system-ui, "Microsoft YaHei", sans-serif; color: #ddd;
         background: #17151c; padding: 24px; }
  code { color: #ffd966; }
</style>
</head>
<body>
<p id="msg">正在读取旧端口缓存…</p>
<script>
(function () {
  var params = new URLSearchParams(location.search);
  var rawTarget = params.get('target') || '';
  var target = '';
  try {
    var u = new URL(rawTarget);
    if (u.protocol === 'http:' &&
        (u.hostname === '127.0.0.1' || u.hostname === 'localhost') &&
        u.port) {
      target = u.origin;
    }
  } catch (e) { /* 没有合法目标就不发送 */ }

  function done(payload) {
    if (target && window.parent && window.parent !== window) {
      window.parent.postMessage(payload, target);
    } else {
      document.getElementById('msg').textContent =
        '请从查分站「本地缓存」里点「尝试读取 8000 旧缓存」发起迁移。';
    }
  }

  function collect() {
    var data = {};
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var k = localStorage.key(i);
        if (k && k.indexOf('arcaea.') === 0) {
          data[k] = localStorage.getItem(k);
        }
      }
    } catch (e) {
      done({ type: 'arcaea-legacy', ok: false, origin: location.origin,
             error: String(e) });
      return;
    }
    done({ type: 'arcaea-legacy', ok: true, origin: location.origin,
           data: data, count: Object.keys(data).length });
  }

  if (document.readyState === 'complete') collect();
  else window.addEventListener('load', collect);
})();
</script>
</body>
</html>
"""


class LegacyHandler(http.server.BaseHTTPRequestHandler):
    """8000 端口上的临时迁移页服务，不提供目录列表。"""

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path not in ('/', '/__local/legacy.html'):
            self.send_error(404, 'Not Found')
            return
        body = LEGACY_PAGE.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


class LegacyServer(ThreadingServer):
    """迁移页专用：不要复用端口。

    Windows 下 SO_REUSEADDR 会让两个进程同时绑同一个端口，
    如果 8000 已被别的程序占着，绑定仍可能「成功」，随后请求实际
    落到谁手里不确定。start_legacy_server 会先探测端口，
    这里再加一道不允许复用的保护。
    """
    allow_reuse_address = False


def _legacy_port_busy():
    """8000 上是否已有程序在监听（用一次本地连接探测）。"""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.settimeout(0.4)
    try:
        probe.connect(('127.0.0.1', LEGACY_PORT))
        return True
    except OSError:
        return False
    finally:
        try:
            probe.close()
        except Exception:
            pass


def start_legacy_server():
    """临时监听 127.0.0.1:8000，供浏览器读取旧 origin 的 localStorage。"""
    global _LEGACY_SERVER, _LEGACY_TIMER
    with _LEGACY_LOCK:
        if _LEGACY_SERVER is not None:
            return True, ''
        if _legacy_port_busy():
            return False, '8000 端口已被其他程序占用，请先关闭它再读取旧缓存'
        try:
            srv = LegacyServer(('127.0.0.1', LEGACY_PORT), LegacyHandler)
        except OSError as e:
            return False, '8000 端口无法监听（%s），请先关闭占用它的程序' % e
        th = threading.Thread(target=srv.serve_forever, daemon=True,
                              name='legacy-cache')
        th.start()
        _LEGACY_SERVER = srv
        _LEGACY_TIMER = threading.Timer(120.0, stop_legacy_server)
        _LEGACY_TIMER.daemon = True
        _LEGACY_TIMER.start()
    return True, ''


def stop_legacy_server():
    """关闭临时迁移服务。shutdown 不能在 serve_forever 的线程里直接调。"""
    global _LEGACY_SERVER, _LEGACY_TIMER
    with _LEGACY_LOCK:
        srv = _LEGACY_SERVER
        _LEGACY_SERVER = None
        timer = _LEGACY_TIMER
        _LEGACY_TIMER = None
    if timer:
        try:
            timer.cancel()
        except Exception:
            pass
    if not srv:
        return

    def _close():
        try:
            srv.shutdown()
        except Exception:
            pass
        try:
            srv.server_close()
        except Exception:
            pass

    threading.Thread(target=_close, daemon=True,
                     name='legacy-cache-stop').start()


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
    debug('local server listening on %s' % url)
    print(f'服务已启动：{url}', flush=True)
    print('按 Ctrl+C 停止', flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        debug('local server stopped by Ctrl+C')
        print('\n已停止')
    except Exception as e:
        # 不让异常静默吞掉——否则用户只看到「服务已停止」却不知为何
        debug('local server crashed: %s: %s' % (type(e).__name__, e))
        print(f'服务异常：{type(e).__name__}: {e}', flush=True)
        raise
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass


if __name__ == '__main__':
    main()