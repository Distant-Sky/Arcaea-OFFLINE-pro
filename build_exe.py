#!/usr/bin/env python3
"""把查分表网站打包成单文件 exe（用户无需安装 Python）。

用法（在本目录执行）：
    python build_exe.py --dev      开发版：终端打印 [debug] 日志
    python build_exe.py --release  发布版：关闭调试日志（release.py 自动用）

产物：
    dist/ArcaeaOFFLINEpro-dev.exe   （--dev）
    dist/ArcaeaOFFLINEpro.exe       （--release / 默认）

⚠ 兼容性（Win7 ~ Win11）：
  * Win7 用户必须用 **Python 3.8 + PyInstaller 5.13.2** 打包（Python 3.9+ 不支持 Win7）。
  * 本机示例：D:\\py38\\python.exe build_exe.py --dev（该环境装有 pyinstaller==5.13.2）。
  * 产物 PE 子系统版本 5.2（<= 6.1），Win7 SP1 及以上可运行；
    Win7 建议装有 VC++ 2015-2019 运行时（PyInstaller 会尽量内置 vcruntime140.dll）。
  * 用 Python 3.12 打包的 exe 仅支持 Win8.1+，不要在 Win7 上分发。

说明：
  * 打包进去的只是「启动器」——网页、data、tools 都是数据文件，会一起打进去。
  * 用户双击 exe 后：解包到临时目录 → 起本地 HTTP 服务 → 自动开浏览器。
  * 依赖（requests / openpyxl）会被自动收集。
"""
import json
import os
import re
import shutil
import subprocess
import sys

# 打包日志里有 ✓ / ✗ 和中文；stdout 被重定向到管道时 Windows 默认用 GBK，
# 遇到 ✓ 会 UnicodeEncodeError —— 表现为「exe 已经打好了，但脚本 exit code 1」。
# 统一切 UTF-8（失败就退回 ASCII 可打字符），保证构建退出码可信。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, 'dist')
BUILD = os.path.join(HERE, 'build')
IS_DEV = '--dev' in sys.argv[1:]
IS_RELEASE = '--release' in sys.argv[1:] or not sys.argv[1:]
_unknown = [a for a in sys.argv[1:] if a not in ('--dev', '--release')]
if _unknown:
    raise SystemExit('未知参数：%s（用法：--dev 或 --release）'
                     % ' '.join(_unknown))
if IS_DEV and IS_RELEASE:
    raise SystemExit('--dev 和 --release 不能同时用')
NAME = 'ArcaeaOFFLINEpro' + ('-dev' if IS_DEV else '')
APP_CONFIG = os.path.join(HERE, 'tools', 'app_config.py')

# 需要一并打包的「数据」路径（相对本目录）
ADD_DATA = [
    ('index.html', '.'),
    ('css', 'css'),
    ('js', 'js'),
    ('data', 'data'),
]
# tools 目录单独处理：只收「运行时真正会调用」的脚本。
# 用白名单而不是黑名单 —— 调试脚本、迁移工具里常写死本机路径/用户名，
# 漏掉一个就会把隐私带进 exe。
TOOLS_DIR = 'tools'
TOOLS_SKIP_PREFIX = '_'
TOOLS_ALLOW = [
    # start.py / serve.py 运行时会 import 或 run_tool 调用的
    'serve.py',
    'export_songs.py',
    'make_demo_data.py',
    'fetch_official_scores.py',
    'build_official_player.py',
    'lowiro_cookies.py',      # 被 fetch_official_scores 依赖
    'debug_log.py',           # 开发版调试日志（DEBUG 由 app_config 控制）
    # 更新系统
    'app_config.py',
    'updater.py',
    'exe_upgrade.py',
]
# 不打包 scan_srv_notes.py：
#   它要联网逐张扫排行榜，只在开发者机器上跑一次；
#   结果已经写进 data/songs.json 的 srvExtra 字段随包分发，用户端不需要它。
# assets 下要打包的子目录
#   jackets_sm : 569 张曲封缩略图（14.6MB，网页必需）
#   img/layouts: 难度按钮等 UI 素材（2MB，网页必需）
#   fonts      : 字体（0.4MB）
#   tables     : 查分表模板（0.2MB）
#   —— 以下「游戏原文件」一律不打包：
#   jackets      164.3MB  曲封原图（网页只用缩略图）
#   img/world     24.9MB  游戏背景原图（已改为渐变兜底）
ASSETS_KEEP = ['fonts', 'jackets_sm', 'tables']
ASSETS_KEEP_SUB = ['img/layouts', 'img/grade']     # assets 下的二级目录白名单（grade = 评级图标）

# 排掉的重型库：本项目的实际运行路径完全用不到它们。
# （playwright/PIL 是我调试期装的分析工具，cryptography 是读 cookie 时的备选，
#   numpy/pandas/matplotlib 是 anaconda 自带的，PyInstaller 会顺着依赖全拉进来）
EXCLUDE_MODULES = [
    'playwright', 'PIL', 'Pillow',
    'numpy', 'pandas', 'matplotlib', 'scipy',
    'IPython', 'jupyter', 'notebook',
    'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'tkinter',
    'lxml', 'bs4', 'html5lib',
    'cryptography', 'Crypto', 'OpenSSL',
    'setuptools', 'pkg_resources', 'pip',
    'pytest', 'unittest', 'doctest',
    'pydoc', 'pdb', 'xmlrpc',
]

# 这些模块一定要进 exe：serve.py 用 http.server 起本地服务，
# 抓分脚本用 urllib 访问官方接口。曾经因为 exclude 掉 xmlrpc 连带
# 把 http.server 排除了，导致 exe 里服务起不来（ModuleNotFoundError）。
KEEP_MODULES = [
    'http.server', 'http', 'socketserver', 'socket', 'sockets',
    'urllib.request', 'urllib.parse', 'urllib.error', 'urllib',
    'email', 'email.parser', 'email.utils',
    'ctypes.wintypes', 'ctypes.util',
    # 下面这些都被抓分脚本用到。曾经写在函数体里，PyInstaller 静态分析
    # 扫不到就把它们裁掉了，用户那边先后报过
    #   ModuleNotFoundError: No module named 'uuid'
    #   ModuleNotFoundError: No module named 'concurrent'
    # 现在代码里已把它们提到模块级；这里再兜一层，保证一定被打进 exe。
    'concurrent', 'concurrent.futures', 'concurrent.futures.thread',
    'uuid', 'datetime', 'threading', 'queue', 'io', 'contextlib',
    'importlib', 'types',
    # tools 下还有几处在函数体内 import 的，一并保底打进 exe
    'csv', 'ctypes', 'subprocess', 'tempfile', 'shutil', 'json', 're',
]


# data 目录里哪些能进 exe。
# 绝对不打包的：data/players 下的任何成绩文件（official.json / official_raw.json /
# 查分表 csv / 存档导出…）—— 那是开发者自己的真实账号数据，泄露出去很严重。
# 只带「所有人通用」的曲目库、以及一份合成的示例数据。
DATA_ALLOW = [
    'data/songs.json',
    'data/pack_names.json',    # 曲包显示名（查分表口径，网页 packOf 会用）
    'data/players/demo.json',
]
# 即使是 demo.json，也要确认它是生成的示例（带 meta.demo 标记）
DATA_FORBID_DIRS = ['data/players']


def build_data_args(sep):
    """只把通用数据打进 exe，绝不打包开发者本人的成绩。"""
    args = []
    data_dir = os.path.join(HERE, 'data')
    if not os.path.isdir(data_dir):
        return args

    for rel in DATA_ALLOW:
        full = os.path.join(HERE, rel.replace('/', os.sep))
        if not os.path.isfile(full):
            print(f'  ! 跳过（不存在）：{rel}')
            continue
        # demo.json 必须是合成的示例数据（meta.kind == 'demo'）
        if rel.endswith('demo.json'):
            try:
                with open(full, encoding='utf-8') as f:
                    d = json.load(f)
                meta = d.get('meta') or {}
                kind = str(meta.get('kind') or '').lower()
                if kind != 'demo' and not meta.get('demo'):
                    print('  ! 警告：demo.json 不是示例数据标记，可能是真实成绩，已跳过')
                    continue
            except Exception as e:
                print(f'  ! demo.json 读取失败（{e}），已跳过')
                continue
        dst = os.path.dirname(rel).replace('/', os.sep) or '.'
        args += ['--add-data', f'{full}{sep}{dst}']
        print(f'  data 打包：{rel}')

    # 列出被排除的成绩文件，让人一眼看到没带上
    players = os.path.join(data_dir, 'players')
    if os.path.isdir(players):
        skipped = [n for n in sorted(os.listdir(players))
                   if os.path.isfile(os.path.join(players, n))]
        if skipped:
            print(f'  data 排除 {len(skipped)} 个玩家成绩文件（含 official.json 等）')
    return args


def build_asset_args(sep):
    """只收集网页真正用得到的子目录。"""
    args = []
    assets = os.path.join(HERE, 'assets')
    if not os.path.isdir(assets):
        return args
    for sub in ASSETS_KEEP:
        p = os.path.join(assets, sub)
        if os.path.isdir(p):
            args += ['--add-data', f'{p}{sep}assets/{sub}']
    for sub in ASSETS_KEEP_SUB:
        p = os.path.join(assets, sub.replace('/', os.sep))
        if os.path.isdir(p):
            args += ['--add-data', f'{p}{sep}assets/{sub}']
    # 未收录谱面的占位封面（assets/img 下、不在上面的白名单子目录里，单独收）
    cover = os.path.join(assets, 'img', 'cover_unknown.webp')
    if os.path.isfile(cover):
        args += ['--add-data', f'{cover}{sep}assets/img']
    # XD 登录 SDK 本地副本（国服扫码用，避免依赖外网 CDN）
    sdk = os.path.join(assets, 'xd-login-sdk.js')
    if os.path.isfile(sdk):
        args += ['--add-data', f'{sdk}{sep}assets']
    return args


def _patch_debug_flag(enabled):
    """把 tools/app_config.py 的 DEBUG 临时改成指定值，返回原始全文。

    打包脚本运行在源码目录里；PyInstaller 会把当时的 app_config.py
    原样收进 exe，所以发布版只需在打包期间写 False，打完立刻恢复源码。
    """
    with open(APP_CONFIG, 'r', encoding='utf-8') as f:
        original = f.read()
    pattern = r'(?m)^DEBUG\s*=\s*(?:True|False)[ \t]*(?:#.*)?$'
    replacement = 'DEBUG = %s' % ('True' if enabled else 'False')
    updated, count = re.subn(pattern, replacement, original, count=1)
    if count != 1:
        raise SystemExit('✗ 找不到 tools/app_config.py 里的 DEBUG 开关，拒绝打包')
    with open(APP_CONFIG, 'w', encoding='utf-8', newline='') as f:
        f.write(updated)
    return original


def _restore_config(original):
    try:
        with open(APP_CONFIG, 'w', encoding='utf-8', newline='') as f:
            f.write(original)
    except Exception as e:
        print(f'  ! 恢复 app_config.py 失败：{e}')
        print('    请手动确认 DEBUG 仍为 True（开发源码），否则 release 会带调试日志。')


def main():
    # 开发版强制 True，发布版（含无参数默认）强制 False；打完恢复源码。
    original = _patch_debug_flag(IS_DEV)
    try:
        return _build()
    finally:
        _restore_config(original)
        print('  已恢复源码 DEBUG 设置')


def _build():
    print('=' * 56)
    print(' 打包 Arcaea OFFLINE pro 为 exe')
    print('=' * 56)
    mode = ('开发版 DEV（DEBUG=True，终端打印 [debug] 日志）'
            if IS_DEV else
            '发布版 RELEASE（DEBUG=False，不输出调试日志）'
            if IS_RELEASE else '按当前 DEBUG 设置')
    print(f' 产物：dist/{NAME}.exe')
    print(f' 模式：{mode}')

    # 清理旧产物。★ 不要整个删 dist：开发版构建不能把旁边已有的
    # 正式版 exe 一起清掉。只删本次目标文件和 build 工作目录。
    os.makedirs(DIST, exist_ok=True)
    target = os.path.join(DIST, NAME + '.exe')
    if os.path.isfile(target):
        try:
            os.remove(target)
        except PermissionError:
            print(f'✗ 目标 exe 正在运行，无法覆盖：{target}')
            print('  请先关闭正在运行的 Arcaea OFFLINE pro（或开发版），再重新打包。')
            return 1
    if os.path.isdir(BUILD):
        shutil.rmtree(BUILD, ignore_errors=True)
    spec = os.path.join(HERE, NAME + '.spec')
    if os.path.isfile(spec):
        os.remove(spec)

    cmd = [sys.executable, '-m', 'PyInstaller',
           '--noconfirm', '--clean', '--onefile',
           '--name', NAME,
           '--distpath', DIST,
           '--workpath', BUILD,
           '--specpath', HERE,
           # 不弹黑框（想调试可改成 --console）
           '--console',
           # 收集依赖
           '--hidden-import', 'requests',
           '--hidden-import', 'openpyxl',
           '--hidden-import', 'xlrd',
           '--hidden-import', 'sqlite3',
           # lowiro_cookies 里是 `from ctypes import wintypes`，
           # PyInstaller 静态分析不到，不显式声明的话打包后 ImportError
           '--hidden-import', 'ctypes.wintypes',
           '--hidden-import', 'ctypes.util',
           ]
    # 本地辅助脚本（tools/*.py）只被「运行时 import」，静态分析看不到，
    # 必须显式声明，否则 exe 里没有它们。只声明白名单里的脚本。
    tools_path = os.path.join(HERE, TOOLS_DIR)
    if os.path.isdir(tools_path):
        for name in TOOLS_ALLOW:
            stem = os.path.splitext(name)[0]
            if stem.isidentifier():
                cmd += ['--hidden-import', stem]
    # 网络/HTTP 相关模块必须保留（见 KEEP_MODULES 注释）
    for mod in KEEP_MODULES:
        cmd += ['--hidden-import', mod]

    # ---- 排掉所有用不到的重型库 ----
    # 这些是开发/调试期装的（playwright 截图、PIL 图像、cryptography 解密等），
    # 不该进最终 exe。之前正是它们把体积撑到 644MB。
    for mod in EXCLUDE_MODULES:
        cmd += ['--exclude-module', mod]
    for src, dst in ADD_DATA:
        p = os.path.join(HERE, src)
        if not os.path.exists(p):
            print(f'  ! 跳过（不存在）：{src}')
            continue
        sep = ';' if os.name == 'nt' else ':'
        if src == 'data':
            cmd += build_data_args(sep)
        else:
            cmd += ['--add-data', f'{p}{sep}{dst}']

    # tools 目录：白名单模式，只收运行时需要的脚本
    tools_path = os.path.join(HERE, TOOLS_DIR)
    packed_tools = []
    if os.path.isdir(tools_path):
        sep = ';' if os.name == 'nt' else ':'
        for name in sorted(os.listdir(tools_path)):
            full = os.path.join(tools_path, name)
            if not os.path.isfile(full):
                continue
            if name not in TOOLS_ALLOW:
                continue
            cmd += ['--add-data', f'{full}{sep}tools']
            packed_tools.append(name)
        print(f'  tools 打包 {len(packed_tools)} 个运行时脚本：'
              f'{", ".join(packed_tools)}')
        skipped = [n for n in sorted(os.listdir(tools_path))
                   if n.endswith('.py') and n not in TOOLS_ALLOW]
        if skipped:
            print(f'  tools 排除 {len(skipped)} 个开发/调试脚本（含本机路径）')

    # assets 按下表逐个收集，避免把 164MB 原图打进去
    sep = ';' if os.name == 'nt' else ':'
    asset_args = build_asset_args(sep)
    cmd += asset_args
    print(f'  assets 打包：{", ".join(ASSETS_KEEP + ASSETS_KEEP_SUB)}')
    print('  跳过游戏原文件：jackets(164MB) / img/world(25MB)')

    # 排除调试残留
    for junk in ('_shots', '_edgeprof', 'build', 'dist', '__pycache__'):
        cmd += ['--exclude-module', junk]

    cmd.append(os.path.join(HERE, 'app_entry.py'))

    print('\n执行：')
    print('  ' + ' '.join(f'"{c}"' if ' ' in c else c for c in cmd[:8]) + ' …')
    print('\n（首次打包约需 1~3 分钟）\n')
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print('\n✗ 打包失败')
        return r.returncode

    exe = os.path.join(DIST, NAME + '.exe')
    if os.path.isfile(exe):
        size = os.path.getsize(exe) / 1024 / 1024
        print(f'\n✓ 打包完成：{exe}（{size:.1f} MB）')
        if IS_DEV:
            print('\n开发版：终端会显示 [debug] 日志；这个 exe 只给开发/排查用。')
            print('发布时用：python build_exe.py --release')
        else:
            print('\n把这个 exe 发给用户，双击即可运行，无需安装 Python。')
    else:
        print('\n✗ 没找到产物')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())