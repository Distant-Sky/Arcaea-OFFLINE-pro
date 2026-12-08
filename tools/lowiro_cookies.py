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


def decrypt_cookie(value: bytes, key):
    if not value:
        return ''
    if value[:3] in (b'v10', b'v11'):
        if key is None:
            raise RuntimeError('cookie 是 v10 加密，但没拿到密钥')
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce, payload = value[3:15], value[15:]
        return AESGCM(key).decrypt(nonce, payload, None).decode('utf-8')
    # 老式 DPAPI 加密
    return dpapi_unprotect(value).decode('utf-8')


def read_cookies(user_data_dir, host_filter=('lowiro',)):
    net = os.path.join(user_data_dir, 'Default', 'Network', 'Cookies')
    src = net if os.path.isfile(net) else os.path.join(user_data_dir, 'Default', 'Cookies')
    dst = os.path.join(tempfile.mkdtemp(), 'Cookies')
    shutil.copy2(src, dst)                       # 浏览器占用着数据库，复制出来读
    key = load_key(user_data_dir)
    con = sqlite3.connect(dst)
    cur = con.cursor()
    where = ' or '.join(["host_key like '%'||?||'%'" for _ in host_filter])
    cur.execute(f'select host_key, name, value, encrypted_value from cookies where {where}',
                tuple(host_filter))
    out = {}
    for host, name, plain, enc in cur.fetchall():
        try:
            val = plain if plain else decrypt_cookie(enc, key)
        except Exception as e:                   # 单条解不开不影响整体
            print(f'  [warn] {host} {name} 解密失败: {e}', file=sys.stderr)
            continue
        out[name] = val
    return out


def default_user_data():
    """探测本机常见的浏览器 User Data 目录（不写死任何用户名）。"""
    local = os.environ.get('LOCALAPPDATA') or ''
    roaming = os.environ.get('APPDATA') or ''
    cands = []
    if local:
        cands += [
            os.path.join(local, 'Tencent', 'QQBrowser', 'User Data'),
            os.path.join(local, 'Microsoft', 'Edge', 'User Data'),
            os.path.join(local, 'Google', 'Chrome', 'User Data'),
        ]
    if roaming:
        cands.append(os.path.join(roaming, 'Tencent', 'QQBrowser', 'User Data'))
    for c in cands:
        if os.path.isdir(c):
            return c
    return ''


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