"""生成 updaters/manifest.json —— 增量更新清单。

新增歌曲后，维护者只需：
    1. 更新 data/songs.json（跑 export_songs.py）
    2. 把新封面放进 assets/jackets_sm/
    3. 运行：python tools/make_manifest.py --game-version 6.0.0
    4. 提交 updates/manifest.json 和变化的数据/封面到仓库

用户端下次启动就会只下载新增的那几个文件。

清单里的 url 默认按 GitHub raw 拼出；改仓库时同步改 tools/app_config.py。
"""
import argparse
import hashlib
import json
import os
import sys
import time

try:
    from . import app_config
except ImportError:
    import app_config

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT_DIR = os.path.join(ROOT, 'updates')
OUT_FILE = os.path.join(OUT_DIR, 'manifest.json')

# 参与增量更新的文件（相对仓库根目录）
# 只放「会随版本变化、用户需要更新」的东西：
#   曲目库、卡片缩略图、UI 素材、查分表模板
INCLUDE_DIRS = [
    'assets/jackets_sm',
    'assets/img/layouts',
    'assets/fonts',
    'assets/tables',
]
INCLUDE_FILES = [
    'data/songs.json',
]

RAW_BASE = 'https://cdn.jsdelivr.net/gh/%s@main/' % app_config.APP_REPO
RAW_FALLBACK = 'https://raw.githubusercontent.com/%s/main/' % app_config.APP_REPO


def url_list(rel):
    """一个文件的全部下载候选，按优先级排列。

    镜像在前：国内直连更稳；镜像没配或挂了，客户端会自动退到
    jsDelivr / raw。这三条地址指向同一份内容，sha256 一致。
    """
    urls = []
    if app_config.MIRROR_BASE:
        urls.append(app_config.MIRROR_BASE.rstrip('/') + '/' + rel)
    urls.append(RAW_BASE + rel)
    urls.append(RAW_FALLBACK + rel)
    return urls


def exe_url_list(exe_release_url):
    """exe 的下载候选。"""
    urls = []
    if app_config.MIRROR_BASE:
        urls.append(app_config.MIRROR_BASE.rstrip('/') + '/ArcaeaOFFLINEpro.exe')
    if exe_release_url:
        urls.append(exe_release_url)
    return urls


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def collect():
    items = []
    for rel in INCLUDE_FILES:
        full = os.path.join(ROOT, rel.replace('/', os.sep))
        if os.path.isfile(full):
            items.append((rel, full))
    for d in INCLUDE_DIRS:
        base = os.path.join(ROOT, d.replace('/', os.sep))
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            full = os.path.join(base, name)
            if not os.path.isfile(full):
                continue
            if name.startswith('.'):
                continue
            rel = d + '/' + name
            items.append((rel, full))
    return items


def main():
    ap = argparse.ArgumentParser(description='生成增量更新清单')
    ap.add_argument('--game-version', default='',
                    help='曲目数据对应的游戏版本，如 6.0.0')
    ap.add_argument('--notes', default='', help='本次更新说明')
    ap.add_argument('--bump', default='',
                    help='同时把启动器版本改成这个值（会写 app_config.py）')
    ap.add_argument('--exe', default='',
                    help='新版本 exe 的下载直链（GitHub Release 资产地址）')
    ap.add_argument('--exe-sha256', default='',
                    help='新版本 exe 的 SHA256（留空则自动从本地 dist 算）')
    ap.add_argument('--code-changed', action='store_true',
                    help='本次发版改了程序代码（需要整包升级）；'
                         '只更新歌曲/封面时不要加这个参数')
    a = ap.parse_args()

    if a.bump:
        p = os.path.join(HERE, 'app_config.py')
        txt = open(p, encoding='utf-8').read()
        import re
        new = re.sub(r"APP_VERSION = '[^']*'",
                     "APP_VERSION = '%s'" % a.bump, txt, count=1)
        if new != txt:
            open(p, 'w', encoding='utf-8').write(new)
            print('启动器版本 → %s' % a.bump)

    items = collect()
    if not items:
        print('没有可打包的文件，检查 INCLUDE_DIRS/INCLUDE_FILES')
        return 1

    files = []
    total = 0
    for rel, full in items:
        size = os.path.getsize(full)
        total += size
        files.append({
            'path': rel,
            'size': size,
            'sha256': sha256_of(full),
            'url': RAW_BASE + rel,
            'urls': url_list(rel),
        })

    # 读当前版本
    ver = app_config.APP_VERSION
    if ver.endswith('-dev'):
        print('  ! 当前是开发版 %s；发布请用 tools/release.py（会自动转正式版）' % ver)
    game_ver = a.game_version
    if not game_ver:
        songs = os.path.join(ROOT, 'data', 'songs.json')
        if os.path.isfile(songs):
            try:
                d = json.load(open(songs, encoding='utf-8'))
                game_ver = (d.get('meta') or {}).get('gameVersion') or ''
            except Exception:
                pass

    # exe 的对外地址一律是 GitHub Release 直链（发布时 release.py 会再对齐一次），
    # 绝不能把本地 dist 路径写进清单——客户端会拿着它去下载，必然 404。
    exe_release_url = (
        'https://github.com/%s/releases/download/v%s/ArcaeaOFFLINEpro.exe'
        % (app_config.APP_REPO, ver))
    exe_url = exe_release_url
    # 优先用显式给定的哈希；否则从本地 dist 下的 exe 现算，
    # 这样发布时清单里的校验值一定和实际发布的文件一致
    exe_sha = a.exe_sha256
    if not exe_sha:
        local_exe = os.path.join(ROOT, 'dist', 'ArcaeaOFFLINEpro.exe')
        if os.path.isfile(local_exe):
            exe_sha = sha256_of(local_exe)
            print('  本地 exe 哈希：%s…' % exe_sha[:16])

    manifest = {
        'app': {
            'name': app_config.APP_NAME,
            'version': ver,
            'repo': app_config.APP_REPO,
        },
        'exe': {
            'version': ver,
            'url': exe_url,
            # download 是 exe 的直链，用于自动整包升级
            'download': exe_release_url,
            # 多源候选：镜像优先，然后 Release 直链
            'urls': exe_url_list(exe_release_url),
            'sha256': exe_sha,
            # codeChanged=True 才要求用户换整个 exe。
            # 只加歌/换封面时它是 False，老版本程序照样能读增量资源，
            # 不必白白下载 20MB。
            'codeChanged': bool(a.code_changed),
            'notes': a.notes,
        },
        'assets': {
            'gameVersion': game_ver,
            'updatedAt': int(time.time()),
        },
        'files': files,
    }

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)

    print('清单已生成：%s' % OUT_FILE)
    print('  启动器版本 : %s' % ver)
    print('  曲目版本   : %s' % (game_ver or '(未知)'))
    print('  文件数     : %d' % len(files))
    print('  总大小     : %.1f MB' % (total / 1024 / 1024))
    return 0


if __name__ == '__main__':
    sys.exit(main())