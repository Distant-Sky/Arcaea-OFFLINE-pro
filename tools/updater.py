"""更新检测与增量资源下载。

设计目标：**不修改 exe**，只往 exe 旁边的 data_extra/ 写变化的部分。

  1. 拉 updates/manifest.json（仓库里维护，见 tools/make_manifest.py）
  2. 对比本地每个文件的哈希，列出「缺失 / 变更」的条目
  3. 只下载这些条目，写到 data_extra/<相对路径>
  4. 程序读数据时优先读 data_extra，于是新歌和封面立刻生效

清单格式：
{
  "app":     {"version": "1.0.0", "minExe": "1.0.0"},
  "exe":     {"version": "1.0.0", "url": "...", "notes": "..."},   # 启动器本体
  "assets":  {"gameVersion": "6.0.0", "updatedAt": 1234567890},
  "files": [
    {"path": "data/songs.json", "size": 423456, "sha256": "...",
     "url": "https://raw.githubusercontent.com/.../data/songs.json"},
    {"path": "assets/jackets_sm/xxx.webp", "size": 11000, "sha256": "..."}
  ]
}

url 省略时按 MANIFEST_URLS 的同级目录拼出来（便于迁移仓库）。
"""
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    from . import app_config
except ImportError:                      # 被当作脚本或父包里导入
    import app_config


def _log(msg):
    print(msg, flush=True)


# ---------------- 网络 ----------------

def _token():
    """可选：从环境变量读 GitHub token（公开仓库不需要）。"""
    return (os.environ.get('ARC_GH_TOKEN')
            or os.environ.get('GITHUB_TOKEN') or '').strip()


def _fetch(url, timeout=None, allow_json=True):
    headers = {
        'User-Agent': '%s/%s' % (
            app_config.APP_NAME.replace(' ', '-'), app_config.APP_VERSION),
        'Accept': 'application/vnd.github+json' if allow_json else '*/*',
    }
    tok = _token()
    if tok and 'api.github.com' in url:
        headers['Authorization'] = 'Bearer %s' % tok
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout or app_config.NET_TIMEOUT) as r:
        return r.read()

    # 注：请求头在公开仓库下即可匿名访问 Release API；
    # 私有仓库必须认证，所以程序优先走 Release 资产里的清单文件。


def _manifest_from_api():
    """从 GitHub Release API 取最新清单。

    注意不能用 /releases/latest：预发布版（prerelease）会被跳过，
    测试版发布后用户就检测不到。这里列出最近若干个 release，
    自己挑「带清单资产且版本号最大」的那个。
    返回 (manifest_dict, base_url) 或抛出异常。
    """
    raw = _fetch(app_config.RELEASE_LIST_API)
    releases = json.loads(raw.decode('utf-8'))
    if not isinstance(releases, list):
        raise ValueError('Release 列表格式不正确')

    best = None       # (version_tuple, tag, url)
    for rel in releases:
        if rel.get('draft'):
            continue
        for a in (rel.get('assets') or []):
            name = a.get('name') or ''
            if not (name.startswith(app_config.MANIFEST_ASSET_PREFIX)
                    and name.endswith('.json')):
                continue
            ver = name[len(app_config.MANIFEST_ASSET_PREFIX):-5]
            key = parse_version(ver)
            if best is None or key > best[0]:
                best = (key, ver, a.get('browser_download_url'))
    if not best or not best[2]:
        raise ValueError('没有找到带更新清单的 Release')

    data = json.loads(_fetch(best[2]).decode('utf-8'))
    if not isinstance(data, dict) or 'files' not in data:
        raise ValueError('清单格式不正确')
    return data, best[2].rsplit('/', 1)[0]


def fetch_manifest():
    """拉取更新清单：多源各试一次，取版本最高的那份。

    顺序：静态源（ECS 镜像 → Release 清单 → raw）→ Release API 兜底。
    镜像优先是因为国内直连快；但镜像可能滞后（定时同步没跑），
    这时不能直接用它（客户端会把旧版本当成「已最新」），
    所以一旦发现镜像版本低于本地，就继续试下一个源，最后取最高版本。
    """
    errors = []
    candidates = []

    def pick(url):
        raw = _fetch(url)
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict) or 'files' not in data:
            raise ValueError('清单格式不正确')
        ver = parse_version((data.get('app') or {}).get('version'))
        return ver, data, url.rsplit('/', 1)[0]

    local = parse_version(app_config.APP_VERSION)
    for url in app_config.MANIFEST_URLS:
        try:
            ver, data, base = pick(url)
            candidates.append((ver, data, base))
            # 已经拿到不低于本地的清单，没必要再试更慢的源
            if ver and local and ver >= local:
                return data, base
        except urllib.error.HTTPError as e:
            errors.append('%s → HTTP %s' % (url, e.code))
        except Exception as e:
            errors.append('%s → %s' % (url, e))

    # 兜底：Release API（实时、无 CDN 缓存，但国内可能很慢）
    try:
        data, base = _manifest_from_api()
        ver = parse_version((data.get('app') or {}).get('version'))
        candidates.append((ver, data, base))
    except Exception as e:
        errors.append('Release API → %s' % e)

    if candidates:
        best = max(candidates, key=lambda c: c[0])
        return best[1], best[2]
    return None, '\n'.join(errors)


def page_exists(url):
    """只发 HEAD 判断 URL 可达（用于检查是否有新 exe）。"""
    req = urllib.request.Request(url, method='HEAD', headers={
        'User-Agent': 'Arcaea-OFFLINE-pro-updater'})
    try:
        with urllib.request.urlopen(req, timeout=app_config.NET_TIMEOUT) as r:
            return r.status < 400
    except Exception:
        return False


# ---------------- 版本比较 ----------------

def parse_version(text):
    """'1.0.0' → (1, 0, 0)。非法或缺失时返回空元组。"""
    if not text:
        return ()
    parts = []
    for seg in str(text).strip().lstrip('vV').split('.'):
        digits = ''.join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(remote, local):
    """remote 是否比 local 新。"""
    r = parse_version(remote)
    l = parse_version(local)
    if not r:
        return False
    if not l:
        return True
    return r > l


# ---------------- 本地状态 ----------------

def overlay_dir():
    """增量资源目录（exe 旁边）。"""
    base = os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, 'frozen', False) else __file__))
    return os.path.join(base, 'data_extra')


def builtin_file(rel):
    """内置资源里的同名文件（只读）。

    * 打包运行：资源在 sys._MEIPASS 下
    * 源码运行：资源在项目根（本文件所在目录的上一级）
    """
    root = getattr(sys, '_MEIPASS', None)
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, rel.replace('/', os.sep))


def file_sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def local_state(manifest):
    """检查清单里每个文件在本地的情况。

    返回 (待下载列表, 已是最新数)。
    本地优先看 data_extra，没有再算内置资源（内置的算「已具备」，不必重下）。
    """
    ov = overlay_dir()
    pending = []
    uptodate = 0
    for item in manifest.get('files', []):
        rel = item.get('path')
        if not rel:
            continue
        rel_fs = rel.replace('/', os.sep)
        ext_path = os.path.join(ov, rel_fs)
        builtin = builtin_file(rel)

        target = ext_path if os.path.isfile(ext_path) else (
            builtin if os.path.isfile(builtin) else None)
        if target is None:
            pending.append(dict(item, reason='缺失'))
            continue
        want = (item.get('sha256') or '').lower()
        if not want:
            uptodate += 1
            continue
        try:
            got = file_sha256(target).lower()
        except OSError:
            pending.append(dict(item, reason='读取失败'))
            continue
        if got == want:
            uptodate += 1
        else:
            pending.append(dict(item, reason='有更新'))
    return pending, uptodate


# ---------------- 下载 ----------------

def _safe_target(ov, rel):
    """把清单里的相对路径转成 data_extra 下的绝对路径，防路径穿越。"""
    rel = rel.replace('\\', '/').lstrip('/')
    if '..' in rel.split('/'):
        raise ValueError('非法路径：%s' % rel)
    dst = os.path.abspath(os.path.join(ov, rel.replace('/', os.sep)))
    if not dst.startswith(os.path.abspath(ov) + os.sep) and \
            dst != os.path.abspath(ov):
        raise ValueError('路径越界：%s' % rel)
    return dst


def _candidate_urls(item, base_url):
    """给一个文件列出所有可尝试的下载地址。

    清单里可能同时有：
      urls  —— 多源数组（镜像优先，GitHub 兜底）
      url   —— 单源，老版本清单只有这个
    都没有时按清单所在目录拼。
    """
    cands = []
    urls = item.get('urls')
    if isinstance(urls, list):
        cands.extend([u for u in urls if isinstance(u, str) and u])
    u = item.get('url')
    if isinstance(u, str) and u and u not in cands:
        cands.append(u)
    if not cands and base_url:
        cands.append(base_url.rsplit('/', 1)[0] + '/'
                     + urllib.parse.quote(item['path']))
    return cands


def download_one(item, base_url, ov, on_progress=None):
    """下载单个文件到 data_extra。返回 (成功?, 说明)。

    多源：清单里的 urls 数组按顺序尝试，任一源成功即可；
    全部失败才报错。sha256 是唯一裁决标准。
    """
    rel = item['path']
    dst = _safe_target(ov, rel)
    candidates = _candidate_urls(item, base_url)
    if not candidates:
        return False, '没有下载地址'

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + '.part'
    want = (item.get('sha256') or '').lower()
    errors = []

    for url in candidates:
        try:
            raw = _fetch(url, timeout=30)
            if want:
                got = hashlib.sha256(raw).hexdigest()
                if got != want:
                    errors.append('%s → 校验失败' % url)
                    continue
            with open(tmp, 'wb') as f:
                f.write(raw)
            os.replace(tmp, dst)
            if on_progress:
                on_progress(rel, len(raw))
            return True, 'OK'
        except Exception as e:
            errors.append('%s → %s' % (url, e))
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    return False, '；'.join(errors[:3])


def download_all(pending, base_url, on_file=None):
    """下载全部待更新文件。返回 (成功数, 失败列表)。"""
    ov = overlay_dir()
    os.makedirs(ov, exist_ok=True)
    ok = 0
    fails = []
    for item in pending:
        success, msg = download_one(item, base_url, ov)
        if success:
            ok += 1
            if on_file:
                on_file(item['path'], 'ok')
        else:
            fails.append((item['path'], msg))
            if on_file:
                on_file(item['path'], 'fail')
    return ok, fails


# ---------------- 对外主入口 ----------------

def check_updates():
    """只检查不下载。

    返回 dict：
      {ok, error, exe_newer, resources_newer, pending, uptodate,
       remote_version, local_version, game_version, manifest, base}
    """
    result = {
        'ok': False, 'error': '', 'exe_newer': False,
        'resources_newer': False, 'pending': [], 'uptodate': 0,
        'remote_version': '', 'local_version': app_config.APP_VERSION,
        'game_version': '', 'manifest': None, 'base': None,
    }
    manifest, base = fetch_manifest()
    if manifest is None:
        result['error'] = base or '无法访问更新服务器'
        return result

    result['ok'] = True
    result['manifest'] = manifest
    result['base'] = base

    app_info = manifest.get('app') or {}
    result['remote_version'] = app_info.get('version') or ''
    assets = manifest.get('assets') or {}
    result['game_version'] = assets.get('gameVersion') or ''

    exe_info = manifest.get('exe') or {}
    exe_ver = exe_info.get('version') or result['remote_version']
    # 只有「改了程序代码」的版本才值得下载 20MB 整包。
    # 仅仅是新增歌曲/封面时 codeChanged=False，走增量即可，
    # 老版本启动器也能正确显示新歌。
    code_changed = bool(exe_info.get('codeChanged'))
    result['exe_newer'] = code_changed and is_newer(
        exe_ver, app_config.APP_VERSION)
    result['exe_version'] = exe_ver
    result['code_changed'] = code_changed
    result['exe_url'] = exe_info.get('url') or app_config.RELEASE_PAGE
    result['exe_download'] = exe_info.get('download') or ''
    result['exe_sha256'] = exe_info.get('sha256') or ''
    result['exe_notes'] = exe_info.get('notes') or ''

    pending, up = local_state(manifest)

    # ★ 版本护栏：本地版本 >= 线上版本时，一个资源都不下载。
    #   资源更新原本只按 sha256 比对，不看版本号——开发者本地把
    #   data/songs.json 改新了，哈希自然和线上不同，就会被判定
    #   「有更新」然后把线上旧文件下载回来覆盖掉，开发成果直接白干。
    #   开发版版本号必须高于线上版，这条护栏才生效（发布流程见
    #   tools/release.py）。
    local_v = parse_version(app_config.APP_VERSION)
    remote_v = parse_version(result['remote_version'])
    if local_v and remote_v and local_v >= remote_v and pending:
        blocked = len(pending)
        pending = []
        result['blocked_by_version'] = blocked
        result['local_ahead'] = True

    result['pending'] = pending
    result['uptodate'] = up
    result['resources_newer'] = bool(pending)
    return result


def apply_updates(check_result, on_file=None, on_done=None):
    """执行下载。返回 (成功数, 失败列表)。"""
    if not check_result.get('ok'):
        return 0, [('', check_result.get('error') or '检查未成功')]
    pending = check_result.get('pending') or []
    if not pending:
        return 0, []
    ok, fails = download_all(pending, check_result.get('base'), on_file)
    if on_done:
        on_done(ok, fails)
    return ok, fails


if __name__ == '__main__':
    r = check_updates()
    if not r['ok']:
        print('检查失败：', r['error'])
        raise SystemExit(1)
    print('本地版本 :', r['local_version'])
    print('远端版本 :', r['remote_version'])
    print('曲目版本 :', r['game_version'])
    print('启动器需更新:', r['exe_newer'])
    print('资源待更新  :', len(r['pending']), '个，已最新', r['uptodate'], '个')
    for p in r['pending'][:20]:
        print('   -', p['path'], '(%s)' % p.get('reason'))