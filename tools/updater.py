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

def _fetch(url, timeout=None):
    req = urllib.request.Request(url, headers={
        'User-Agent': '%s/%s' % (
            app_config.APP_NAME.replace(' ', '-'), app_config.APP_VERSION),
        'Accept': 'application/json, */*',
    })
    with urllib.request.urlopen(req, timeout=timeout or app_config.NET_TIMEOUT) as r:
        return r.read()


def fetch_manifest():
    """拉取更新清单。依次尝试各个源，都失败返回 (None, 错误信息)。"""
    errors = []
    base = None
    for url in app_config.MANIFEST_URLS:
        try:
            raw = _fetch(url)
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict) or 'files' not in data:
                raise ValueError('清单格式不正确')
            base = url.rsplit('/', 1)[0]
            return data, base
        except urllib.error.HTTPError as e:
            errors.append('%s → HTTP %s' % (url, e.code))
        except Exception as e:
            errors.append('%s → %s' % (url, e))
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
    """内置资源里的同名文件（只读）。"""
    root = getattr(sys, '_MEIPASS', None) or os.path.dirname(
        os.path.abspath(__file__))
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


def download_one(item, base_url, ov, on_progress=None):
    """下载单个文件到 data_extra。返回 (成功?, 说明)。"""
    rel = item['path']
    dst = _safe_target(ov, rel)
    url = item.get('url')
    if not url:
        if not base_url:
            return False, '没有下载地址'
        url = base_url.rsplit('/', 1)[0] + '/' + urllib.parse.quote(rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + '.part'
    try:
        raw = _fetch(url, timeout=30)
        want = (item.get('sha256') or '').lower()
        if want:
            got = hashlib.sha256(raw).hexdigest()
            if got != want:
                return False, '校验失败（文件可能被改动）'
        with open(tmp, 'wb') as f:
            f.write(raw)
        os.replace(tmp, dst)
        if on_progress:
            on_progress(rel, len(raw))
        return True, 'OK'
    except Exception as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False, str(e)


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
    result['exe_newer'] = is_newer(exe_ver, app_config.APP_VERSION)
    result['exe_url'] = exe_info.get('url') or app_config.RELEASE_PAGE
    result['exe_download'] = exe_info.get('download') or ''
    result['exe_sha256'] = exe_info.get('sha256') or ''
    result['exe_notes'] = exe_info.get('notes') or ''

    pending, up = local_state(manifest)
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