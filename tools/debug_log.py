#!/usr/bin/env python3
"""开发版调试日志开关。

DEBUG 的**唯一来源**是 tools/app_config.py 里的 DEBUG：
  * 开发时保持 True，终端会多打印 `[debug] ...`；
  * build_exe.py --release 打包前会临时把它改成 False，发布版不会输出。
这样发出去的 release 不会把内部请求细节暴露给用户，开发版又有完整日志。

注意：不要把密码、Cookie、账号明文写进日志；这里只打请求路径、
阶段、耗时、错误类型这类排查用信息。
"""
import sys


def _load_flag():
    try:
        import app_config
        return bool(getattr(app_config, 'DEBUG', False))
    except Exception:
        return False


DEBUG = _load_flag()


def is_enabled():
    return DEBUG


def debug(msg):
    """打印开发调试日志到 stderr；release 包里 DEBUG=False 时什么都不做。"""
    if not DEBUG:
        return
    try:
        print('[debug] ' + str(msg), file=sys.stderr, flush=True)
    except Exception:
        # 控制台编码/已关闭等极端情况绝不能影响主流程
        try:
            enc = getattr(sys.stderr, 'encoding', None) or 'ascii'
            safe = ('[debug] ' + str(msg)).encode(enc, 'replace').decode(enc, 'replace')
            print(safe, file=sys.stderr, flush=True)
        except Exception:
            pass