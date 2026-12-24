"""一键发版：生成清单 → 打包 → 推 Release → 上传清单资产。

用法：
    python tools/release.py --version 1.0.1 --game-version 6.1.0 --notes "新增 5 首曲目"

做四件事：
  1. 把 APP_VERSION 改成 --version
  2. 生成 updates/manifest.json（含每个资源文件的哈希）
  3. 打包 dist/查分站.exe
  4. 用 gh 创建 Release，上传 exe 和清单

清单上传成两个资产：
    manifest-<版本>.json   ← 不可变，供按版本回查
    manifest.json          ← 固定名，由 API 读取（每次发版覆盖）
程序读的是 Release API 里名字匹配 manifest-*.json 的最新一个，
所以「发布即生效」，不受 raw CDN 缓存影响。
"""
import argparse
import json
import os
import re
import subprocess
import sys

# 发版日志里会带 build_exe 输出的 ✓ 等符号；stdout 被管道/重定向时 Windows
# 默认 GBK，会在打印时 UnicodeEncodeError（此时 exe 已经打包完，留下半发版状态）。
# 统一切 UTF-8，保证脚本能完整跑到最后一步。
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import app_config  # noqa: E402


def sh(cmd, check=True, capture=True):
    print('  $ %s' % ' '.join(cmd))
    r = subprocess.run(cmd, cwd=ROOT, capture_output=capture, text=True,
                       encoding='utf-8', errors='replace')
    if capture and r.stdout:
        for line in r.stdout.strip().splitlines()[-6:]:
            print('    ' + line)
    if check and r.returncode != 0:
        print('  ! 失败（退出码 %d）' % r.returncode)
        if capture and r.stderr:
            print('    ' + r.stderr.strip()[-500:])
        raise SystemExit(1)
    return r


def set_version(ver):
    p = os.path.join(HERE, 'app_config.py')
    txt = open(p, encoding='utf-8').read()
    new = re.sub(r"APP_VERSION = '[^']*'", "APP_VERSION = '%s'" % ver, txt, count=1)
    open(p, 'w', encoding='utf-8').write(new)
    print('  版本号 → %s' % ver)


def main():
    ap = argparse.ArgumentParser(description='一键发版')
    ap.add_argument('--version', default='',
                    help='启动器版本；省略时自动取当前 dev 版本去掉 -dev')
    ap.add_argument('--game-version', default='', help='曲目数据版本，如 6.1.0')
    ap.add_argument('--notes', default='', help='更新说明')
    ap.add_argument('--skip-build', action='store_true', help='跳过打包（复用 dist 里的 exe）')
    ap.add_argument('--prerelease', action='store_true', help='标记为预发布（测试版）')
    ap.add_argument('--code-changed', action='store_true',
                    help='本次改动了程序代码，需要用户整包升级；'
                         '只更新歌曲/封面时不要加')
    ap.add_argument('--dry-run', action='store_true', help='只生成清单和打包，不推送')
    a = ap.parse_args()

    ver = a.version.lstrip('vV')
    # 没指定版本时，从当前 dev 版本推导：1.1.1-dev → 1.1.1
    if not ver:
        dev = app_config.APP_VERSION
        ver = dev[:-4] if dev.endswith('-dev') else dev
        if not re.fullmatch(r'\d+\.\d+\.\d+', ver):
            print('当前版本 %r 不是 dev 格式（应形如 1.1.1-dev），请显式给 --version'
                  % app_config.APP_VERSION)
            return 1
    print('=== 发版 %s ===' % ver)

    # 1. 版本号
    print('\n[1/5] 设置版本号')
    set_version(ver)
    import importlib
    importlib.reload(app_config)

    # 2. 打包
    exe = os.path.join(ROOT, 'dist', 'ArcaeaOFFLINEpro.exe')
    if a.skip_build and os.path.isfile(exe):
        print('\n[2/5] 跳过打包，复用 %s' % exe)
    else:
        print('\n[2/5] 打包 exe（发布版，关闭调试日志）')
        sh([sys.executable, os.path.join(ROOT, 'build_exe.py'), '--release'])
        if not os.path.isfile(exe):
            print('  ! 打包产物不存在')
            return 1

    # 3. 生成清单
    print('\n[3/5] 生成更新清单')
    cmd = [sys.executable, os.path.join(HERE, 'make_manifest.py'),
           '--game-version', a.game_version or '', '--notes', a.notes]
    if a.code_changed:
        cmd.append('--code-changed')
    sh(cmd)

    manifest_path = os.path.join(ROOT, 'updates', 'manifest.json')
    m = json.load(open(manifest_path, encoding='utf-8'))
    exe_sha = (m.get('exe') or {}).get('sha256') or ''
    print('  文件数 %d，exe 哈希 %s…' % (len(m['files']), exe_sha[:16]))

    # 4. 上传清单到「指针」Release，让程序能读到最新清单
    if a.dry_run:
        print('\n[4/5] --dry-run，不推送')
        print('\n完成（未发布）')
        return 0

    print('\n[4/5] 提交并推送仓库')
    sh(['git', 'add', 'data/songs.json', 'assets/jackets_sm',
        'updates/manifest.json', 'tools/app_config.py'])
    sh(['git', 'commit', '-m', 'release v%s: %s' % (ver, a.notes or '更新')],
       check=False)
    sh(['git', 'push', 'origin', 'main'], check=False)

    print('\n[5/5] 创建 Release 并上传')
    tag = 'v%s' % ver
    named_manifest = os.path.join(ROOT, 'updates', 'manifest-%s.json' % ver)
    # 清单里 exe 的直链指向本版本的资产（英文名，不会被 GitHub 改名）
    m['exe']['download'] = (
        'https://github.com/%s/releases/download/%s/ArcaeaOFFLINEpro.exe'
        % (app_config.APP_REPO, tag))
    json.dump(m, open(named_manifest, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    json.dump(m, open(manifest_path, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    # 覆盖同名 release
    sh(['gh', 'release', 'delete', tag, '--yes'], check=False)
    create = ['gh', 'release', 'create', tag, exe, named_manifest,
              '--title', '%s v%s' % (app_config.APP_NAME, ver),
              '--notes', a.notes or '版本 %s' % ver]
    if a.prerelease:
        create.append('--prerelease')
    sh(create)

    # 4.5 更新「稳定指针」Release（manifest-latest）。
    #   app_config.MANIFEST_URLS 第一顺位读的就是 releases/download/manifest-latest/manifest.json，
    #   以前发版只建版本 Release、没建这个指针，那条 URL 一直是 404（只能靠 Release API 兜底）。
    #   这里用固定 tag、固定资产名，--latest=false 保证它不抢「最新版本」。
    #   指针失败不影响本次发版：客户端还有 Release API 兜底。
    pointer_tag = 'manifest-latest'
    try:
        probe = sh(['gh', 'release', 'view', pointer_tag], check=False)
        if probe.returncode != 0:
            sh(['gh', 'release', 'create', pointer_tag,
                '--title', '更新清单（稳定指针）',
                '--notes', '客户端从这个固定地址读取最新清单；发版脚本自动覆盖。',
                '--latest=false'], check=False)
        sh(['gh', 'release', 'upload', pointer_tag, manifest_path, '--clobber'])
    except SystemExit:
        print('  ! 稳定指针清单没上传成功（客户端会走 Release API 兜底，'
              '不影响本次发版）')

    # 提交修正后的清单
    sh(['git', 'add', 'updates'], check=False)
    sh(['git', 'commit', '-m', 'chore: 清单直链指向 v%s' % ver], check=False)
    sh(['git', 'push', 'origin', 'main'], check=False)

    print('\n完成：https://github.com/%s/releases/tag/%s'
          % (app_config.APP_REPO, tag))

    # 发版完成 → 本地转成下一个 dev 版本，保证开发版永远高于线上。
    try:
        next_dev = _next_dev(ver)
        set_version(next_dev)
        sh(['git', 'add', 'tools/app_config.py'])
        sh(['git', 'commit', '-m', 'chore: 开发版版本号 → %s' % next_dev],
           check=False)
        sh(['git', 'push', 'origin', 'main'], check=False)
        print('本地开发版 → %s（高于线上 %s）' % (next_dev, ver))
    except Exception as e:
        print('! 自动切回 dev 版本失败：%s' % e)
    return 0


def _next_dev(ver):
    """发版后的开发版版本号：1.1.1 → 1.1.2-dev（永远高于线上）。"""
    parts = [int(x) for x in ver.split('.')]
    parts[-1] += 1
    return '.'.join(str(x) for x in parts) + '-dev'


if __name__ == '__main__':
    sys.exit(main())