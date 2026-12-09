"""从 QQBrowser（Chromium 内核）本地 Cookie 库读出 arcaea.lowiro.com 的登录 cookie。

只用一次、只读，解密后的值只在内存里，用于调用官方接口抓成绩，不写盘、不外传。
Chromium Windows 的加密方式：DPAPI(Protect) 保护的 AES-256-GCM 密钥 + 每个 cookie 的 v10 前缀。
"""
import base64
import ctypes
import json
import os
import sqlite3
import sys
import tempfile
import shutil
from ctypes import wintypes

CRYPT32 = ctypes.windll.crypt32
KERNEL32 = ctypes.windll.kernel32


class DATA_BLOB(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def dpapi_unprotect(data: bytes) -> bytes:
    inp = DATA_BLOB(len(data), ctypes.cast(ctypes.c_char_p(data), ctypes.POINTER(ctypes.c_char)))
    out = DATA_BLOB()
    if not CRYPT32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError('CryptUnprotectData 失败')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        KERNEL32.LocalFree(out.pbData)


def load_key(user_data_dir):
    """Local State 里的 os_crypt.encrypted_key 去掉 'DPAPI' 前缀后解密"""
    p = os.path.join(user_data_dir, 'Local State')
    if not os.path.isfile(p):
        return None
    state = json.load(open(p, encoding='utf-8'))
    enc = state.get('os_crypt', {}).get('encrypted_key')
    if not enc:
        return None
    raw = base64.b64decode(enc)
    if raw[:5] == b'DPAPI':
        raw = raw[5:]
    return dpapi_unprotect(raw)


class V20CookieError(Exception):
    """浏览器用 v20 加密了 cookie，外部无法解密。

    Edge/Chrome 新版本把 cookie 密钥和浏览器进程/设备绑定，
    任何外部程序都解不开（这是厂商有意为之的安全机制）。
    遇到这种情况只能引导用户改用扫码登录。
    """


def decrypt_cookie(value: bytes, key):
    if not value:
        return ''
    if value[:3] == b'v20':
        raise V20CookieError(
            '浏览器使用了新的 v20 加密，外部程序无法解密 '
            '（Edge/Chrome 有意限制）。请改用 TapTap 扫码登录。')
    if value[:3] in (b'v10', b'v11'):
        if key is None:
            raise RuntimeError('cookie 是 v10 加密，但没拿到密钥')
        # 打包后的 exe 里没有 cryptography（体积原因被 exclude），
        # 这时直接抛出可读的提示，而不是 ModuleNotFoundError 吓人一跳。
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            raise V20CookieError(
                '这个浏览器用的是 v10 加密，当前 exe 没有解密组件。'
                '请改用 TapTap 扫码登录。') from None
        nonce, payload = value[3:15], value[15:]
        return AESGCM(key).decrypt(nonce, payload, None).decode('utf-8')
    # 老式 DPAPI 加密
    return dpapi_unprotect(value).decode('utf-8')


VSS_PS_TEMPLATE = r'''
$ErrorActionPreference = 'Stop'
$src = '{SRC}'
$dst = '{DST}'
$drive = [System.IO.Path]::GetPathRoot($src)

# 1) 尝试创建卷影副本
$created = $false
try {
    $cls = [WMIClass]'root\cimv2:Win32_ShadowCopy'
    $res = $cls.Create($drive, 'ClientAccessible')
    if ($res.ReturnValue -ne 0) { throw "ShadowCopy.Create 返回 $($res.ReturnValue)" }
    $created = $true
    $sid = $res.ShadowID
} catch {
    Write-Error "创建卷影副本失败：$($_.Exception.Message)"
    exit 11
}

try {
    $sc = Get-CimInstance Win32_ShadowCopy | Where-Object { $_.ID -eq $sid }
    if (-not $sc) { throw '找不到刚创建的卷影副本' }
    $dev = $sc.DeviceObject
    # 卷影路径形如 \\?\GLOBALROOT\Device\HarddiskVolumeShadowCopy12
    $rel = $src.Substring($drive.Length)
    $vssPath = $dev.TrimEnd('\') + '\' + $rel
    if (-not (Test-Path -LiteralPath $vssPath)) {
        throw "卷影里找不到文件：$vssPath"
    }
    Copy-Item -LiteralPath $vssPath -Destination $dst -Force

    # ★ 关键：提权进程创建的文件，普通进程读不了。
    #   这里显式放开权限，让当前登录用户可以读。
    try {
        $owner = '{OWNER}'
        if ($owner) {
            $acl = Get-Acl -LiteralPath $dst
            $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
                $owner, 'Read', 'Allow')
            $acl.AddAccessRule($rule)
            Set-Acl -LiteralPath $dst -AclObject $acl
        }
    } catch {
        # 授权失败不算致命，外面还能用其他方式读
    }
    Write-Output 'OK'
} finally {
    # 一定要删掉，否则每次失败都会残留一个占空间的卷影
    if ($created) {
        try {
            $sc2 = Get-CimInstance Win32_ShadowCopy | Where-Object { $_.ID -eq $sid }
            if ($sc2) { $sc2 | Remove-CimInstance -ErrorAction SilentlyContinue }
        } catch { }
    }
}
'''

# 提权后输出结果的落点：放在用户自己可写的临时目录
def _elevated_tmp_dir():
    d = os.path.join(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir(),
                     'ArcaeaScores_tmp')
    os.makedirs(d, exist_ok=True)
    return d


def _current_user():
    """当前登录账户的 DOMAIN\\user 形式，用于给提权产出的文件授权。"""
    dom = os.environ.get('USERDOMAIN') or ''
    usr = os.environ.get('USERNAME') or ''
    if dom and usr:
        return f'{dom}\\{usr}'
    return usr


def is_admin():
    """当前进程是否具备管理员权限。"""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _copy_via_vss(src, dst, timeout=90):
    """用卷影副本(VSS)绕过浏览器的独占锁读取 cookie 库。

    Edge/Chrome 运行时以独占方式持有 Cookies 文件，普通读取一律
    报 WinError 32。卷影副本是文件系统层的快照，天然绕开文件锁。

    需要管理员权限。返回 (成功?, 错误信息)。
    """
    import subprocess
    import tempfile

    drive = os.path.splitdrive(os.path.abspath(src))[0]
    if not drive:
        return False, '无法确定源文件所在盘符'

    script = VSS_PS_TEMPLATE.replace('{SRC}', src.replace("'", "''")) \
                            .replace('{DST}', dst.replace("'", "''")) \
                            .replace('{OWNER}', _current_user())
    fd, ps_path = tempfile.mkstemp(suffix='.ps1')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8-sig') as f:
            f.write(script)
        r = subprocess.run(
            ['powershell', '-NoProfile', '-NonInteractive',
             '-ExecutionPolicy', 'Bypass', '-File', ps_path],
            capture_output=True, text=True, timeout=timeout)
        out = (r.stdout or '').strip()
        err = (r.stderr or '').strip()
        if r.returncode == 0 and 'OK' in out and os.path.isfile(dst):
            return True, ''
        return False, (err or out or f'退出码 {r.returncode}')[:300]
    except subprocess.TimeoutExpired:
        return False, '卷影副本操作超时'
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'
    finally:
        try:
            os.unlink(ps_path)
        except Exception:
            pass


def read_cookies_with_vss_escalation(src, dst, ask_cb=None):
    """读取被浏览器独占的 cookie 库，必要时请求管理员权限走卷影副本。

    @param ask_cb  回调(问题文字) -> bool，用于向用户确认是否提权；
                   为 None 时不提权，只做普通尝试。
    @returns (成功?, 错误信息)

    为什么需要提权：
      Edge/Chrome 从 v20 加密起，cookie 库被进程独占，普通读取报 WinError 32。
      卷影副本(VSS)是系统级快照，能绕开文件锁，但创建它需要管理员权限。
    """
    import subprocess
    import tempfile

    # 1) 先试普通方式（浏览器没开、或旧版浏览器时能成功）
    try:
        _copy_cookie_db(src, dst)
        return True, ''
    except Exception as e:
        first_err = f'{type(e).__name__}: {e}'

    if is_admin():
        ok, err = _copy_via_vss(src, dst)
        return ok, err or first_err

    if ask_cb is not None:
        if not ask_cb('读取浏览器的登录状态需要管理员权限（用于创建卷影副本\n'
                      '绕过 Edge/Chrome 对 cookie 文件的独占锁）。\n\n'
                      '是否以管理员身份继续？'):
            return False, '需要管理员权限才能读取已打开浏览器的登录状态'

    # 2) 用提权子进程执行卷影副本脚本。
    #    输出落到用户可写的目录，并让脚本显式放开读权限——
    #    提权进程建的文件默认普通进程读不了。
    work = _elevated_tmp_dir()
    staged = os.path.join(work, 'Cookies_%d' % os.getpid())
    if os.path.exists(staged):
        try:
            os.remove(staged)
        except Exception:
            pass

    owner = _current_user()

    script = VSS_PS_TEMPLATE.replace('{SRC}', src.replace("'", "''")) \
                            .replace('{DST}', staged.replace("'", "''")) \
                            .replace('{OWNER}', owner.replace("'", "''"))
    fd, ps_path = tempfile.mkstemp(suffix='.ps1')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8-sig') as f:
            f.write(script)
        cmd = ("$p = Start-Process powershell -WindowStyle Hidden -ArgumentList "
               f"'-NoProfile','-ExecutionPolicy','Bypass','-File','{ps_path}' "
               "-Verb RunAs -Wait -PassThru; exit $p.ExitCode")
        r = subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                           capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            detail = (r.stderr or r.stdout or '').strip()[:200]
            return False, detail or f'提权进程退出码 {r.returncode}'
        if not os.path.isfile(staged):
            return False, '卷影副本执行完成但没拿到文件'

        # 3) 拷到调用方指定的位置再交回去
        try:
            shutil.copy2(staged, dst)
        except PermissionError:
            # 授权没生效时的退路：直接读内存再写
            with open(staged, 'rb') as f:
                data = f.read()
            with open(dst, 'wb') as f:
                f.write(data)
        finally:
            try:
                os.remove(staged)
            except Exception:
                pass
        return True, ''
    except subprocess.TimeoutExpired:
        return False, '提权操作超时（用户可能取消了 UAC 授权）'
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'
    finally:
        try:
            os.unlink(ps_path)
        except Exception:
            pass


def _copy_cookie_db(src, dst):
    """把浏览器占用的 cookie 库安全复制出来。

    浏览器运行时 Cookies 文件通常被独占打开，shutil.copy2 会抛 WinError 32。
    依次尝试三种办法，尽量在浏览器开着时也能读到：
      1. sqlite 只读 URI（immutable）—— 不落磁盘锁，最快
      2. sqlite backup API —— 走 SQLite 自己的读锁拿一致快照
      3. 普通复制 —— 浏览器关闭时可用
    """
    for opener in (
        lambda: sqlite3.connect(f'file:{src}?mode=ro&immutable=1', uri=True),
        lambda: sqlite3.connect(src),
    ):
        try:
            s = opener()
            d = sqlite3.connect(dst)
            with d:
                s.backup(d)
            d.close()
            s.close()
            return
        except Exception:
            for h in ('s', 'd'):
                obj = locals().get(h)
                try:
                    if obj is not None:
                        obj.close()
                except Exception:
                    pass
            continue
    # 都被独占锁挡下：抛出去，交给上层决定要不要提权走 VSS
    shutil.copy2(src, dst)


def read_cookies(user_data_dir, host_filter=('lowiro',), profile='Default',
                 ask_escalate=None):
    """读出指定 profile 下匹配 host 的 cookie。

    @param ask_escalate  可选回调(问题文字)->bool。
        浏览器把 cookie 文件独占时，传了这个回调就会先询问用户，
        同意后用管理员权限走卷影副本读取。
    """
    base = os.path.join(user_data_dir, profile)
    net = os.path.join(base, 'Network', 'Cookies')
    src = net if os.path.isfile(net) else os.path.join(base, 'Cookies')
    if not os.path.isfile(src):
        return {}
    dst = os.path.join(tempfile.mkdtemp(), 'Cookies')
    if ask_escalate is not None:
        ok, err = read_cookies_with_vss_escalation(src, dst, ask_cb=ask_escalate)
        if not ok:
            raise OSError(err or '读取 cookie 失败')
    else:
        _copy_cookie_db(src, dst)                # 浏览器占用着数据库，复制出来读
    key = load_key(user_data_dir)
    con = sqlite3.connect(dst)
    cur = con.cursor()
    where = ' or '.join(["host_key like '%'||?||'%'" for _ in host_filter])
    cur.execute(f'select host_key, name, value, encrypted_value from cookies where {where}',
                tuple(host_filter))
    out = {}
    v20_count = 0
    for host, name, plain, enc in cur.fetchall():
        try:
            val = plain if plain else decrypt_cookie(enc, key)
        except V20CookieError:
            # 新版浏览器的 v20 加密，外部解不开，单独统计以便上层给准话
            v20_count += 1
            if name == 'sid':
                raise
            continue
        except Exception as e:                   # 单条解不开不影响整体
            print(f'  [warn] {host} {name} 解密失败: {e}', file=sys.stderr)
            continue
        out[name] = val
    con.close()
    if v20_count and 'sid' not in out:
        raise V20CookieError(
            f'这个浏览器有 {v20_count} 条 cookie 使用了 v20 加密，外部无法解密。'
            '请改用 TapTap 扫码登录。')
    return out


def browser_dirs():
    """列出本机所有装了 Chromium 内核浏览器（不写死用户名）。

    顺序：QQBrowser → Edge → Chrome。
    注意这只是「候选顺序」，能不能拿到 sid 要看 read_cookies 的结果：
    QQBrowser 常常只是装过、登录的是国际服，而用户实际用的是 Edge。
    """
    local = os.environ.get('LOCALAPPDATA') or ''
    roaming = os.environ.get('APPDATA') or ''
    cands = []
    if local:
        cands += [
            os.path.join(local, 'Tencent', 'QQBrowser', 'User Data'),
            os.path.join(local, 'Microsoft', 'Edge', 'User Data'),
            os.path.join(local, 'Google', 'Chrome', 'User Data'),
            os.path.join(local, 'BraveSoftware', 'Brave-Browser', 'User Data'),
        ]
    if roaming:
        cands += [
            os.path.join(roaming, 'Tencent', 'QQBrowser', 'User Data'),
            os.path.join(roaming, 'Microsoft', 'Edge', 'User Data'),
            os.path.join(roaming, 'Google', 'Chrome', 'User Data'),
        ]
    seen, out = set(), []
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        if os.path.isdir(c):
            out.append(c)
    return out


def profiles_of(user_data_dir):
    """找出这个浏览器下所有 profile 目录名（Default、Profile 1、Profile 2…）。"""
    names = []
    try:
        for n in os.listdir(user_data_dir):
            if n == 'Default' or n.startswith('Profile '):
                p = os.path.join(user_data_dir, n)
                if os.path.isdir(p):
                    names.append(n)
    except Exception:
        pass
    # Default 排最前
    names.sort(key=lambda x: (x != 'Default', x))
    return names


def default_user_data():
    """兼容旧调用：返回第一个候选目录（不保证有登录态）。"""
    ds = browser_dirs()
    return ds[0] if ds else ''


def find_sid_cookie(host_filter=('lowiro',), verbose=False, ask_cb=None,
                    allow_vss=True):
    """在所有浏览器、所有 profile 里找 sid，返回 (cookie 字符串, 来源说明)。

    这正是「Edge 里已经登录、程序却读不到」的根源：
    旧实现只看第一个存在的目录（往往是没登录的 QQBrowser），
    且只读 Default 一个 profile。

    @param ask_cb     可选回调(问题文字)->bool。
        遇到「浏览器独占锁」时，先做一轮不提权的尝试收集候选，
        再有针对性地询问用户是否提权（只在需要时才打扰）。
    @param allow_vss  是否允许走管理员提权 + 卷影副本。
        无人值守场景（exe 启动流程）必须传 False —— 那里没人点 UAC，
        会一直卡住。
    """
    env_dir = os.environ.get('QQBROWSER_USER_DATA')
    dirs = [env_dir] if env_dir else browser_dirs()

    # 第一轮：不提权，先把能读的都读了
    locked = []          # 因独占锁没读成的 (ud, prof, label)
    v20_hit = []         # 用了 v20 加密、解不开的 (label, prof)
    for ud in dirs:
        label = os.path.basename(os.path.dirname(ud)) or ud
        for prof in profiles_of(ud):
            try:
                ck = read_cookies(ud, host_filter=host_filter, profile=prof)
            except V20CookieError:
                v20_hit.append((label, prof))
                if verbose:
                    print(f'  · {label}/{prof} 使用 v20 加密，外部无法解密')
                continue
            except Exception as e:
                msg = str(e)
                if 'WinError 32' in msg or 'being used' in msg or '正由另一进程' in msg \
                        or '正在使用' in msg:
                    locked.append((ud, prof, label))
                    if verbose:
                        print(f'  · {label}/{prof} 被浏览器独占，稍后处理')
                else:
                    if verbose:
                        print(f'  · {label}/{prof} 读取失败：{msg[:80]}')
                continue
            hit = _pick_sid(ck, label, prof, verbose)
            if hit:
                return hit

    # 第二轮：只对被独占的库询问一次提权
    if locked and ask_cb is not None and allow_vss:
        names = '、'.join(f'{lb}/{pf}' for _, pf, lb in locked)
        question = (f'{names} 的登录数据正在被浏览器占用（Edge/Chrome 会独占这个文件）。\n\n'
                    '读取它需要管理员权限（创建卷影副本绕过文件锁）。\n'
                    '这只是只读地取一次登录状态，不会修改任何浏览器数据。\n\n'
                    '是否以管理员身份继续？\n'
                    '（点「否」的话，可以改用 TapTap 扫码登录）')
        if ask_cb(question):
            for ud, prof, label in locked:
                try:
                    ck = read_cookies(ud, host_filter=host_filter, profile=prof,
                                      ask_escalate=lambda _q: True)
                except V20CookieError:
                    v20_hit.append((label, prof))
                    if verbose:
                        print(f'  · {label}/{prof} 提权读到数据了，但是 v20 加密，解不开')
                    continue
                except Exception as e:
                    if verbose:
                        print(f'  · {label}/{prof} 提权读取仍失败：{str(e)[:100]}')
                    continue
                hit = _pick_sid(ck, label, prof, verbose)
                if hit:
                    return hit

    # 把「到底为什么没读到」写进第二个返回值，供上层给出准确提示
    if v20_hit:
        names = '、'.join(f'{lb}/{pf}' for lb, pf in v20_hit)
        return None, f'V20:{names}'
    if locked:
        return None, 'LOCKED'
    return None, ''


def _pick_sid(ck, label, prof, verbose):
    """从 cookie 字典里挑出 sid，返回 (cookie 字符串, 来源) 或 None。"""
    if 'sid' in ck:
        if verbose:
            print(f'  ✓ 在 {label}/{prof} 找到登录态')
        keep = {k: v for k, v in ck.items() if k in ('sid', 'ctrcode', 'lang')}
        return '; '.join(f'{k}={v}' for k, v in keep.items()), f'{label}/{prof}'
    if verbose and ck:
        print(f'  · {label}/{prof} 有 cookie 但没有 sid（未登录？）')
    return None


def main():
    ud = os.environ.get('QQBROWSER_USER_DATA') or default_user_data()
    if not ud:
        print('没有找到浏览器数据目录，请用环境变量 QQBROWSER_USER_DATA 指定')
        return 1
    print('浏览器数据目录：', ud)
    cookies = read_cookies(ud)
    print('解出的 cookie 名：', sorted(cookies))
    if 'sid' in cookies:
        v = cookies['sid']
        print(f'sid 长度 {len(v)}，前 6 位 {v[:6]}…')
    else:
        print('没有找到 sid')
    return 0


if __name__ == '__main__':
    sys.exit(main())
