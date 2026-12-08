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


def run_tool(name, *args, timeout=900):
    """执行 tools 下的脚本，返回 (ok, 输出末尾)。"""
    path = os.path.join(TOOLS, name)
    if not os.path.isfile(path):
        return False, f'脚本不存在: {name}'
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        p = subprocess.run([sys.executable, path, *args], cwd=TOOLS,
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout, env=env)
        tail = (p.stdout or '')[-1500:] + (p.stderr or '')[-600:]
        return p.returncode == 0, tail
    except subprocess.TimeoutExpired:
        return False, '超时'
    except Exception as e:
        return False, str(e)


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

        old = dict(os.environ)
        try:
            os.environ.update(extra_env)
            ok1, tail1 = run_tool('fetch_official_scores.py', *args)
            if not ok1:
                msg = (tail1 or '').strip().splitlines()
                return self._json(500, {'ok': False, 'stage': 'fetch',
                                        'error': msg[-1] if msg else '抓取失败',
                                        'log': tail1})
            ok2, tail2 = run_tool('build_official_player.py', *args)
            if not ok2:
                msg = (tail2 or '').strip().splitlines()
                return self._json(500, {'ok': False, 'stage': 'build',
                                        'error': msg[-1] if msg else '转换失败',
                                        'log': tail2})
            return self._json(200, {'ok': True, 'stage': 'done', 'log': tail1[-400:]})
        finally:
            os.environ.clear()
            os.environ.update(old)


def main():
    socketserver.TCPServer.allow_reuse_address = True
    # allow_reuse_address 只管 TIME_WAIT；Windows 上还要设这个，
    # 否则刚关掉又启动时会报「端口已被占用」
    socketserver.TCPServer.daemon_threads = True
    try:
        httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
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