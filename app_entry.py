#!/usr/bin/env python3
"""打包成 exe 的入口。

与 start.py 的区别：
  * start.py  用于「有 Python 环境」的开发/自用场景
  * 本文件  用于 PyInstaller 打包，双击 exe 即可运行，用户无需安装 Python

打包后资源（网页、data、tools）被解包到 sys._MEIPASS，
而需要「写入」的数据（用户缓存等）放在 exe 同目录，避免只读问题。
"""
import os
import sys

# PyInstaller 打包后控制台默认是 GBK，输出 ✓ ⚠ 这类字符会直接崩掉。
# 这里强制把标准输出切成 UTF-8（失败就退回 ASCII 可打字符），
# 同时把控制台代码页设为 65001，避免中文显示成乱码。
if os.name == 'nt':
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

# PyInstaller 单文件模式：资源在 _MEIPASS，临时目录只读
FROZEN = getattr(sys, 'frozen', False)
BUNDLE = getattr(sys, '_MEIPASS', None) if FROZEN else None


def base_dir():
    """资源根目录：打包后是解包目录，未打包是脚本所在目录。"""
    if BUNDLE:
        return BUNDLE
    return os.path.dirname(os.path.abspath(__file__))


def exe_dir():
    """exe 所在目录（用户数据写这里）。"""
    if FROZEN:
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def main():
    root = base_dir()
    sys.path.insert(0, root)
    # start.py 与打包入口同目录；它用 __file__ 定位资源，指向解包目录
    import start
    return start.main()


if __name__ == '__main__':
    raise SystemExit(main())