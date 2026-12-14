"""用官方 webapi 抓取自己账号的全部成绩（需要登录 cookie）。

接口（从官方前端 bundle 里找到的）：
    GET <API>/webapi/score/song/me/all?difficulty=<0-4>&page=<n>&sort=score&term=
返回的 r.value 里带成绩列表与分页信息。

两套服务器，接口路径完全相同，只有域名不同：
    global  国际服  页面 arcaea.lowiro.com   接口 https://webapi.lowiro.com
    cn      国服    页面 arcaea.xd.cn        接口 https://arcaea.xd.cn
国服前端用 axios baseURL="//arcaea.xd.cn" 且 withCredentials，所以接口就在主域下。

用法：
    python tools/fetch_official_scores.py --server global   # 国际服 → official_raw.json
    python tools/fetch_official_scores.py --server cn       # 国服   → official_cn_raw.json
    python tools/fetch_official_scores.py --no-browser      # 只打印，不写文件
"""
import argparse
import contextlib
import datetime
import io
import json
import os
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# 本地模块也在这里导：打包时 PyInstaller 只认模块级 import，
# 写在函数体里的 import 会被判成「用不到」而裁掉——uuid / concurrent
# 就是因为这个先后报过 ModuleNotFoundError。
try:
    from lowiro_cookies import find_sid_cookie
except Exception:                      # 缺依赖时不至于整个脚本起不来
    find_sid_cookie = None

# 各服务器的接口域名 / 登录站 / cookie 域关键字
SERVERS = {
    'global': {
        'api': 'https://webapi.lowiro.com',
        'site': 'https://arcaea.lowiro.com',
        'host_filter': 'lowiro',
        'out': 'official_raw.json',
        'label': '国际服',
    },
    'cn': {
        'api': 'https://arcaea.xd.cn',
        'site': 'https://arcaea.xd.cn',
        'host_filter': 'xd.cn',
        'out': 'official_cn_raw.json',
        'label': '国服',
    },
}
RC = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')

# 登录后服务器下发的全部 cookie（sid / ctrcode / csrf …）
# 国服前端把 csrf 的值塞进 X-CSRF-TOKEN 请求头来防跨站，缺了它就 400。
SESSION_COOKIES = {}

# CDN（阿里云）的临时 cookie，不是会话的一部分，发过去反而可能干扰
CDN_COOKIE_NAMES = ('acw_tc', 'cdn_sec_tc', 'aliyungf_tc')


def _cookie_pairs(headers):
    """按出现顺序取 Set-Cookie 的 (name, value)，跳过 CDN 的临时 cookie。"""
    out = []
    for raw in (headers.get_all('Set-Cookie') or []):
        first = raw.split(';', 1)[0].strip()
        if '=' not in first:
            continue
        name, value = first.split('=', 1)
        name, value = name.strip(), value.strip()
        if not name or not value or name in CDN_COOKIE_NAMES:
            continue
        out.append((name, value))
    return out


def _absorb(pairs):
    """把响应里最新的会话 cookie 记下来（同名取最后一个，和浏览器一致）。"""
    for name, value in pairs:
        SESSION_COOKIES[name] = value


def _seed_cookie_string(cookie):
    """把 'k=v; k2=v2' 形式的 Cookie 串装进 SESSION_COOKIES。"""
    if not cookie:
        return
    for part in str(cookie).split(';'):
        if '=' not in part:
            continue
        name, value = part.split('=', 1)
        name, value = name.strip(), value.strip()
        if name and value and name not in CDN_COOKIE_NAMES:
            SESSION_COOKIES[name] = value


def cookie_header(cookie=None):
    """当前应当发送的 Cookie 头。

    ★ 始终用 SESSION_COOKIES 里最新的值，而不是调用方那个最初拿到的字符串：
      国服登录时服务器会连发几个同名 sid（先匿名、后登录），浏览器会保留
      最后一个；如果一直拿最初那串去翻成绩，服务器就回 400 / error_code 203。
      这就是「扫码成功、验证接口也过，但导入成绩失败」的根因。
    """
    if not SESSION_COOKIES:
        _seed_cookie_string(cookie)
    return '; '.join('%s=%s' % (k, v) for k, v in SESSION_COOKIES.items())


def _probe_json(url, site, cookie):
    """用指定的 Cookie 发一次请求，返回 (HTTP 状态, JSON, 原始文本, Set-Cookie 对)。

    不修改 SESSION_COOKIES：验证多个候选 sid 时不能互相污染。
    """
    csrf = ''
    for part in str(cookie).split(';'):
        if part.strip().startswith('csrf='):
            csrf = part.split('=', 1)[1].strip()
    headers = {
        'User-Agent': UA,
        'Accept': 'application/json',
        'Referer': site + '/zh/profile/scores',
        'Origin': site,
        'Cookie': cookie,
    }
    if csrf:
        headers['X-CSRF-TOKEN'] = csrf
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode('utf-8', 'replace')
            try:
                return r.status, json.loads(body), body, _cookie_pairs(r.headers)
            except Exception:
                return r.status, None, body, _cookie_pairs(r.headers)
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')
        return e.code, None, body, []
    except Exception as e:
        return 0, None, '%s: %s' % (type(e).__name__, e), []


def auth_headers(site):
    """按国服前端的方式补上防跨站请求头。

    前端 axios 配置（从 main.js 逆向得到）：
        baseURL: '//arcaea.xd.cn'
        xsrfCookieName: 'csrf'        → 请求头 X-CSRF-TOKEN = csrf cookie 的值
        xsrfHeaderName: 'X-CSRF-TOKEN'
        withCredentials: true

    ★ 这是国服和国际服最大的差别：只发 Cookie 一定回 400。
    """
    headers = {
        'User-Agent': UA,
        'Accept': 'application/json',
        'Referer': site + '/zh/profile/scores',
        'Origin': site,
    }
    csrf = SESSION_COOKIES.get('csrf')
    if csrf:
        headers['X-CSRF-TOKEN'] = csrf
    return headers


def exchange_xd_session(api, site, kid, mac_key):
    """用网页扫码拿到的 kid / macKey 换取登录会话（sid）。

    国服真实流程（从官网 bundle 的 Kg 函数逆向）：

        Kg = async ({provider, ...rest}) => {
            const fd = new FormData;
            for (const [k, v] of Object.entries(rest)) fd.set(k, v);
            return U.post(`/authapi/auth/login/oauth/${provider}`, fd);
        }
        调用处：oauthLogin({provider:'taptap', login_provider:'xd',
                            mac_key, kid})

    所以正确端点是 POST /authapi/auth/login/oauth/taptap，
    body 是 multipart/form-data，字段为 login_provider / mac_key / kid。

    ⚠ 旧实现打的是 /authapi/auth/login/exchange，那是「用 Bearer token
    换会话」的另一个接口（Ng 函数），把 kid/mac_key 当表单发过去
    不会被识别，网关就干等到超时返回 504 —— 这就是之前一直 504 的原因。
    """
    # 手工拼 multipart/form-data（标准库没有直接的 FormData）
    #   ★ 这里不用 uuid 模块：它在 PyInstaller 打包后可能被裁掉
    #     （uuid 是函数内导入，静态分析扫不到），表现为
    #     ModuleNotFoundError: No module named 'uuid'。
    #     boundary 只要够随机不重复即可，用 os.urandom 足够。
    boundary = '----XDLogin' + os.urandom(16).hex()
    fields = {'login_provider': 'xd', 'mac_key': mac_key, 'kid': kid}
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n')
    payload = (''.join(parts) + f'--{boundary}--\r\n').encode('utf-8')

    url = f'{api}/authapi/auth/login/oauth/taptap'
    print(f'  · 登录凭证: kid={str(kid)[:8]}…（长度 {len(str(kid))}），'
          f'mac_key 长度 {len(str(mac_key))}')
    req = urllib.request.Request(url, data=payload, method='POST', headers={
        'Content-Type': f'multipart/form-data; boundary={boundary}',
        'User-Agent': UA,
        'Accept': 'application/json',
        'Referer': site + '/zh/login',
        'Origin': site,
    })

    # 网关偶发 502/503/504，退避重试几次再放弃
    last_err = None
    raw, ck = '', []
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read().decode('utf-8', 'replace')
                ck = r.headers.get_all('Set-Cookie') or []
            break
        except urllib.error.HTTPError as e:
            if e.code in (502, 503, 504) and attempt < 3:
                wait = 3 * (attempt + 1)
                print(f'  · 登录接口 {e.code}，{wait}s 后重试…')
                time.sleep(wait)
                last_err = e
                continue
            # 4xx 是凭证本身的问题，把服务器给的原因翻出来
            detail = ''
            try:
                detail = e.read().decode('utf-8', 'replace')[:200]
            except Exception:
                pass
            if e.code == 401:
                raise SystemExit(
                    'TapTap 登录凭证无效或已过期（HTTP 401'
                    + (f'，{detail}' if detail else '') + '）。\n'
                    '  ▶ 请重新点「国服登录」再扫一次码。') from None
            if e.code in (400, 403, 422):
                raise SystemExit(
                    f'登录请求被拒绝（HTTP {e.code}'
                    + (f'：{detail}' if detail else '') + '）。\n'
                    '  ▶ 请重新扫码；若持续出现，请反馈。') from None
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
                last_err = e
                continue
            raise
    else:
        raise last_err
    # 从 Set-Cookie 里捞会话 cookie
    #   ★ 从官网 bundle 逆向出的关键事实：
    #     1) axios 配置 xsrfCookieName:'csrf' / xsrfHeaderName:'X-CSRF-TOKEN'，
    #        有 csrf 的请求要把它放进请求头（否则服务器判跨站 → 400）。
    #     2) 登录失败(401)时服务器**也会**下发 sid，所以不能只看「有没有 sid」
    #        来判断登录成功，必须看 HTTP 状态码（下面 401 分支已先抛异常）。
    #     3) 登录成功时服务器会连发**多个同名 sid**：先匿名会话、后登录会话。
    #        浏览器的规则是「同名 cookie 取最后一个」，游戏接口只认最后那个。
    #        以前固定取第一个：扫码能过、/webapi/user/me 也能过，但翻成绩时
    #        服务器回 400 / error_code 203 —— 这正是「扫码成功却导入失败」。
    #        现在把候选 sid 逐个拿去请求成绩接口，哪个能读到成绩就用哪个。
    #     4) cookie 值保留原始的 URL 编码形式（s%3A…），不要 unquote，
    #        服务器按原样比对。
    #     5) acw_tc / cdn_sec_tc / aliyungf_tc 是 CDN 的 cookie，不属于会话，
    #        由 _cookie_pairs 统一忽略。
    pairs = _cookie_pairs(r.headers)
    sids = [v for (name, v) in pairs if name == 'sid']
    others = [(name, v) for (name, v) in pairs if name != 'sid']
    if sids or others:
        # 只打印 cookie 名字和长度：日志可能被用户贴出来，别泄露完整会话
        print('  · 登录响应 cookie：' + ', '.join(
            '%s(len=%d)' % (name, len(str(value))) for (name, value) in pairs))
    if not sids:
        # 有些情况会话在响应 JSON 里而不是 Set-Cookie
        try:
            j = json.loads(raw)
            val = j.get('value') if isinstance(j, dict) else None
            for src in (j, val):
                if isinstance(src, dict) and src.get('sid'):
                    sids = [str(src['sid'])]
                    if src.get('csrf'):
                        others.append(('csrf', str(src['csrf'])))
                    break
        except Exception:
            pass
    if not sids:
        raise SystemExit(
            '登录接口返回成功，但没下发会话 cookie。\n'
            f'  服务器返回：{raw[:200]}\n'
            '  ▶ 请重新扫码；若持续出现，请反馈这段内容。')

    def mk(seq):
        parts = ['%s=%s' % (n, v) for (n, v) in others]
        parts += ['sid=%s' % v for v in seq]
        return '; '.join(parts)

    candidates, seen = [], set()

    def add(label, cookie):
        if cookie and cookie not in seen:
            seen.add(cookie)
            candidates.append((label, cookie))

    # 浏览器语义：同名 cookie 后到的覆盖先到的 → 用最后一个 sid
    add('最后一个 sid', mk(sids[-1:]))
    add('第一个 sid', mk(sids[:1]))
    add('按原始顺序全部带上', mk(sids))
    add('倒序全部带上', mk(list(reversed(sids))))
    for i, s in enumerate(sids, 1):
        add('sid #%d' % i, mk([s]))

    # ★ 不再猜哪个 sid 是对的，直接拿真正要用的接口试：
    #   成绩接口能读出 value（且不是 null）的那个，才是这次登录的会话。
    probe_score = _page_url(api, 2, 1, 'date')
    probe_me = api + '/webapi/user/me'
    tried = []
    chosen = None
    best_me = None                       # 服务器认的那个账号的资料（排查 1401 用）
    for label, cand in candidates:
        st, data, text, resp_pairs = _probe_json(probe_score, site, cand)
        val = data.get('value') if isinstance(data, dict) else None
        if st == 200 and isinstance(val, dict):
            chosen = (label, cand, resp_pairs)
            break
        # 没通过就把 /me 的结果也记下来，方便判断到底是会话不对还是接口变了
        st_me, data_me, text_me, _ = _probe_json(probe_me, site, cand)
        me_val = data_me.get('value') if isinstance(data_me, dict) else None
        if isinstance(me_val, dict) and best_me is None:
            best_me = me_val
        who = ''
        if isinstance(me_val, dict):
            who = me_val.get('name') or me_val.get('display_name') or ''
            who = (who + ' ' if who else '') + '(user_id=%s, arcaea_online_expire_ts=%s)' % (
                me_val.get('user_id'), me_val.get('arcaea_online_expire_ts'))
        tried.append('%s → 成绩接口 HTTP %s %s；/me HTTP %s %s' % (
            label, st, (text or '')[:80].replace('\n', ' '),
            st_me,
            who or ((text_me or '')[:60].replace('\n', ' '))))

    if chosen is None:
        print('  ✗ 登录成功，但成绩接口不认这次会话：')
        for line in tried:
            print('    · ' + line)
        _absorb(others)                 # 至少把 csrf 等留着，便于后续诊断
        hint = ''
        if isinstance(best_me, dict):
            print('  · 服务器认的账号：%s（user_id=%s，Arcaea Online 到期时间戳=%s）'
                  % (best_me.get('name'), best_me.get('user_id'),
                     best_me.get('arcaea_online_expire_ts')))
            if _sub_expired(best_me):
                print('  · ⚠ 这个账号没有生效中的 Arcaea Online 订阅，'
                      '成绩接口因此回 error_code 1401')
                hint = ('  · 原因：账号 %s 没有生效中的 Arcaea Online 订阅（到期时间戳 0）。\n'
                        '  ▶ 先在 %s 开通/续费 Arcaea Online；或者用另一个已订阅账号的'
                        '浏览器会话（「用 Cookie 抓取」）。' % (best_me.get('name'), site))
        raise SystemExit(
            '扫码登录成功，但成绩接口拒绝这次会话（不是「没有成绩」）。\n'
            + (hint + '\n' if hint else '')
            + '  ▶ 若订阅正常，请重新扫码一次并把程序旁边的 fetch-error.log 发给作者。')

    label, cand, resp_pairs = chosen
    print(f'  ✓ 会话已通过成绩接口验证（{label}）')
    SESSION_COOKIES.clear()
    _seed_cookie_string(cand)
    _absorb(resp_pairs)                 # 响应里若换了 cookie，以最新的为准
    return cookie_header()


def _sub_expired(me_val):
    """账号的 Arcaea Online 订阅是否没生效（到期时间戳 <= 0 或没有这个字段）。"""
    ts = me_val.get('arcaea_online_expire_ts') if isinstance(me_val, dict) else None
    try:
        return not ts or float(ts) <= 0
    except (TypeError, ValueError):
        return False


def _dump_who(cookie_str, api, site, prefix='  '):
    """打印这个会话对应的账号身份 / 订阅状态（排查 1401 用）。"""
    try:
        st, data, text, _ = _probe_json(api + '/webapi/user/me', site, cookie_str)
    except Exception:
        return None
    val = data.get('value') if isinstance(data, dict) else None
    if not isinstance(val, dict):
        print(prefix + '· /webapi/user/me：HTTP %s %s'
              % (st, (text or '')[:80].replace('\n', ' ')))
        return None
    print(prefix + '· 这个会话的账号：%s（user_id=%s，Arcaea Online 到期时间戳=%s）'
          % (val.get('name'), val.get('user_id'), val.get('arcaea_online_expire_ts')))
    if _sub_expired(val):
        print(prefix + '· ⚠ 该账号没有生效中的 Arcaea Online 订阅 → 成绩接口会回 error_code 1401')
    return val


def build_cookie(host_filter='lowiro', api=None, site=None):
    """取登录态。优先用网页扫码交过来的 kid/macKey，其次读本地浏览器。

    ★ 读浏览器时会把「所有浏览器 × 所有 profile」都试一遍：
      用户常常是 Edge/Chrome 里登着，而机器上另装了没登录的 QQBrowser。
      旧实现只取第一个存在的浏览器目录，就会误报「没登录」。

    ★ 扫码这条路只能拿到「账号会话」：/webapi/user/me 能过，但成绩接口回
      400 / error_code 1401（服务器认为这个会话没资格读成绩）。所以扫码
      读不到成绩时不再干等用户重扫，而是自动退到「浏览器里已登录的会话」，
      并且两条路都先用成绩接口验证过再往下走。
    """
    api = api or 'https://arcaea.xd.cn'
    site = site or 'https://arcaea.xd.cn'
    kid = os.environ.get('XD_KID')
    mac = os.environ.get('XD_MACKEY')
    SESSION_COOKIES.clear()          # 每次取登录态都从干净状态开始，别用上次的旧会话
    qr_err = None

    def _usable(cookie_str):
        """拿真正要用的成绩接口验证会话；能用返回 True。"""
        st, data, text, _pairs = _probe_json(
            _page_url(api, 2, 1, 'date'), site, cookie_str)
        val = data.get('value') if isinstance(data, dict) else None
        if st == 200 and isinstance(val, dict):
            return True
        print('  ✗ 这个会话读不到成绩（HTTP %s %s）'
              % (st, (text or '')[:80].replace('\n', ' ')))
        _dump_who(cookie_str, api, site)
        return False

    if kid and mac:
        report_phase('正在用扫码凭证换取登录会话…')
        print('  · 使用网页扫码得到的凭证换取会话…')
        try:
            return exchange_xd_session(api, site, kid, mac)
        except SystemExit as e:
            qr_err = str(e)
            print('  ✗ ' + qr_err.splitlines()[0])
            print('  · 扫码会话读不到成绩，改试浏览器里已有的登录状态…')

    # 网页里填了账号密码，服务端已经换成会话，直接用它
    direct = (os.environ.get('LOWIRO_COOKIE') or '').strip()
    if direct:
        report_phase('已通过账号登录，正在准备抓取…')
        print('  · 使用网页登录得到的会话…')
        SESSION_COOKIES.clear()
        _seed_cookie_string(direct)
        if _usable(cookie_header()):
            return cookie_header()
        raise SystemExit(
            '登录得到的会话读不到成绩（服务器拒绝了这个会话）。\n'
            '  ▶ 请在浏览器里重新登录 ' + site + ' 后再试。')

    report_phase('正在从浏览器读取登录状态…')
    print(f'  · 正在从浏览器读取 {host_filter} 的登录状态…')

    # 只有国服（xd.cn）才在必要时询问管理员权限：
    # 国服登录态常存在 Edge 里，而 Edge 会独占 cookie 文件。
    # 国际服保持原样，不打扰用户。
    is_cn = 'xd.cn' in str(host_filter) or (site or '').endswith('xd.cn')
    ask_cb = None
    if is_cn and not _non_interactive():
        ask_cb = _ask_admin_escalation

    # 无人值守（exe 启动流程、服务端）时不要走提权分支：
    # 它要起 UAC 弹窗、还要等卷影副本，一旦没人点就卡住整个启动。
    allow_vss = ask_cb is not None
    cookie, source = find_sid_cookie(host_filter=(host_filter,), verbose=True,
                                     ask_cb=ask_cb, allow_vss=allow_vss)
    if cookie:
        print(f'  ✓ 已从 {source} 取得登录态')
        SESSION_COOKIES.clear()
        _seed_cookie_string(cookie)
        if _usable(cookie_header()):
            print('  ✓ 浏览器里的会话可以直接读成绩')
            return cookie_header()
        print('  ✗ 浏览器里的登录状态也读不到成绩')
        lines = ['浏览器里的登录状态读不到成绩（服务器拒绝）。']
        if qr_err:
            lines.append('  · 扫码会话也是同样结果：' + qr_err.strip().splitlines()[0])
        lines += ['',
                  '  ▶ 在浏览器里退出登录、重新登录 ' + site + '，再点一次「更新成绩」。']
        raise SystemExit('\n'.join(lines))

    # 两条路都不通：把原因说清楚，别让用户对着「没找到 sid」猜
    lines = []
    if qr_err:
        lines.append('① 扫码换来的会话被成绩接口拒绝：'
                     + qr_err.strip().splitlines()[0])
    else:
        lines.append('① 这次没有可以用扫码凭证。')
    if source == 'LOCKED':
        lines.append('② 浏览器里的登录状态正被浏览器占用，读不到。')
        lines += ['',
                  '  ▶ 请完全退出 Edge / Chrome（任务栏里也退出），再点一次「更新成绩」。',
                  '    程序会直接用浏览器里已经登录好的会话，不用再扫码。']
    elif source.startswith('V20:'):
        lines.append(f'② 浏览器数据是 v20 加密，外部程序无法解密（{source[4:]}）。')
        lines += ['',
                  f'  ▶ 用浏览器打开 {site} 登录一次，然后完全关闭浏览器，再点「更新成绩」。']
    else:
        lines.append(f'② 没有在任何浏览器里找到 {host_filter} 的登录状态。')
        lines += ['',
                  f'  ▶ 先用浏览器打开 {site} 登录（TapTap 扫码或账号密码都行），',
                  '    然后完全关闭浏览器，再回来点「更新成绩」。']
    raise SystemExit('\n'.join(lines))


def _non_interactive():
    """无人值守环境（服务端调用/CI）里不要弹窗询问。"""
    return os.environ.get('ARCACA_CN_NO_ASK') == '1' or not sys.stdin.isatty()


def _ask_admin_escalation(question):
    """在控制台里询问是否提权；返回 True/False。"""
    print()
    for line in question.splitlines():
        print('  ' + line)
    try:
        ans = input('  [y/N] ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        return False
    return ans in ('y', 'yes', '是')


def get_json(url, cookie, timeout=15, retries=2, site='https://arcaea.lowiro.com'):
    """请求接口并解析 JSON。

    重试策略针对网关类错误放宽：
      502 / 503 / 504 是国服常见的网关超时/过载，通常几秒后就好，
      所以退避时间更长、次数更多；其它错误保持原样。
    """
    last = None
    for attempt in range(retries + 1):
        try:
            hdrs = auth_headers(site)
            hdrs['Cookie'] = cookie_header(cookie)
            with urllib.request.urlopen(urllib.request.Request(
                    url, headers=hdrs), timeout=timeout) as r:
                body = r.read().decode('utf-8')
                _absorb(_cookie_pairs(r.headers))
                return json.loads(body)
        except Exception as e:                    # 超时 / 连接重置 / 5xx 都重试
            last = e
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise last


def get_json_resilient(url, cookie, timeout=12, site='https://arcaea.lowiro.com',
                       max_wait=45):
    """对网关类错误（502/503/504）做退避重试。

    504 Gateway Time-out 表示网关等后端超时，往往是瞬时拥塞；
    直接失败会让整个抓取中断，所以这里重试。

    ★ max_wait 是硬上限，必须真的守住：
      旧代码只判断「发请求前有没有超时」，但每次 urlopen 自己还能再等
      timeout 秒，于是 45 秒的上限形同虚设，单个请求能拖到几十秒，
      16 路并发时整批一起拖，进度条就停在那里不动（看着像卡死）。
      现在每轮把剩余时间也作为 urlopen 的超时，保证总时长不超过 max_wait。
    """
    deadline = time.time() + max_wait
    delay = 0.8
    attempt = 0
    while True:
        left = deadline - time.time()
        if left <= 0:
            raise TimeoutError('请求超时（已重试 %d 次，共 %.0fs）'
                               % (attempt, max_wait))
        attempt += 1
        try:
            hdrs = auth_headers(site)
            hdrs['Cookie'] = cookie_header(cookie)
            with urllib.request.urlopen(urllib.request.Request(
                    url, headers=hdrs), timeout=min(timeout, left)) as r:
                body = r.read().decode('utf-8')
                # 服务器可能在任意响应里更新会话 cookie（同名取最后），
                # 抓成绩期间也一直跟着最新的走
                _absorb(_cookie_pairs(r.headers))
                return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code in (502, 503, 504) and time.time() < deadline:
                if attempt <= 3:
                    print(f'    网关 {e.code}，{delay:.1f}s 后重试（第 {attempt} 次）…')
                time.sleep(min(delay, max(0, deadline - time.time())))
                delay = min(delay * 1.6, 8)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if time.time() < deadline:
                if attempt <= 3:
                    print(f'    网络异常（{type(e).__name__}），{delay:.1f}s 后重试…')
                time.sleep(min(delay, max(0, deadline - time.time())))
                delay = min(delay * 1.6, 8)
                continue
            raise


def _page_url(api, rc, page, sort):
    return (f'{api}/webapi/score/song/me/all?'
            + urllib.parse.urlencode({"difficulty": rc, "page": page,
                                      "sort": sort, "term": ""}))


# ---------------------------------------------------------------
# 进度上报
#   全量抓取要 1~2 分钟。没有进度的话用户会以为卡死并关闭窗口。
#   这里统一发一条机器可读的行（PROGRESS_PREFIX 开头），
#   服务端解析出来给网页做进度条，人看的普通日志照旧照常打印。
# ---------------------------------------------------------------
PROGRESS_PREFIX = '@@PROGRESS@@'


class AuthExpired(Exception):
    """服务器不认这次登录（401/403）。

    单独定义一个类型，是为了让 main 能把「会话失效」和「账号没有成绩」
    区分开：前者要提示重新登录，后者才是真的空账号。
    """


class DiffUnavailable(Exception):
    """某一档（PST/PRS/FTR…）整个抓不到。

    以前这种失败直接 return [], 0，外层无感，最后拿着残缺数据宣布
    「导入成功」——用户看到的就是「少了几个难度」。现在抛出来，
    由 fetch_all 决定怎么提示。
    """


def report_progress(done, total, note='', diff_idx=0, diff_n=0, label=''):
    """发一条进度。

    done/total  当前难度内已抓/总数（条数）
    diff_idx/n  第几档 / 共几档（1 起），让用户知道整体到哪了
    label       当前难度名（PST/PRS…）
    """
    try:
        print(f'{PROGRESS_PREFIX}' + json.dumps(
            {'done': done, 'total': total, 'note': note,
             'diff': diff_idx, 'diffs': diff_n, 'label': label},
            ensure_ascii=False), flush=True)
    except Exception:
        pass


def report_phase(text):
    """报告一个没有具体数字的阶段，例如「正在登录」「正在读取登录状态」。

    这样用户从点下按钮开始就能看到进展，而不是先干等几秒空白。
    """
    try:
        print(f'{PROGRESS_PREFIX}' + json.dumps(
            {'phase': text}, ensure_ascii=False), flush=True)
    except Exception:
        pass


def _fetch_range(cookie, rc, api, site, pages, sort='date', verbose=False,
                 progress=None, max_workers=8):
    """并发抓取同一难度的若干页，返回 [(page, records)]。

    接口每页只给 10 条，全量要翻几十上百页。原来一页一页串行等，
    国际服单次约 1.3 秒，翻 100 页就是两分多钟，前端 fetch 早就断了。
    这里用线程池把多页同时发出去，总体耗时降到原来的几分之一。

    并发数别开太大：官方网关对突发请求会限流（表现为超时/504），
    8 路是在「够快」和「不触发限流」之间实测较稳的值。
    """
    results = []

    def one(pg, attempts=3):
        url = _page_url(api, rc, pg, sort)
        for attempt in range(attempts):
            try:
                # 单页 20 秒封顶：并发时网关更容易慢，但也不能让一页拖住整批
                data = get_json_resilient(url, cookie, site=site, max_wait=15)
                break
            except urllib.error.HTTPError as e:
                # 400/401/403 不能当成「这页失败」混过去，否则整档数据悄悄缺光，
                # 外层还以为账号没成绩。国服对无效会话回的是 400。
                if e.code in (400, 401, 403):
                    raise AuthExpired(
                        f'会话失效（HTTP {e.code}），服务器不认这次登录') from None
                # 网关 5xx/限流：退避重试，避免整页成绩悄悄缺失
                if attempt < attempts - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return pg, None
            except Exception:
                if attempt < attempts - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return pg, None
        val = data.get('value') if isinstance(data, dict) else None
        if not val:
            return pg, []
        return pg, (val.get('scores') or [])

    done = 0
    failed = 0
    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(pages)))) as ex:
        futs = {ex.submit(one, pg): pg for pg in pages}
        for fut in as_completed(futs):
            pg, recs = fut.result()
            done += 1
            if progress:
                progress(done, len(pages))
            if recs is None:               # 这一页彻底失败
                failed += 1
                continue
            results.append((pg, recs))
    if failed and verbose:
        print(f'  [{RC[rc]}] 有 {failed} 页请求失败，这部分成绩可能缺失')
    results.sort(key=lambda x: x[0])
    return results


def _fetch_one_pass(cookie, rc, api, site, sort='score', pause=0.25, verbose=False,
                    since_ts=None, diff_idx=1, diff_n=1):
    """完整翻一遍某个难度，返回 (记录列表, count)。

    since_ts：增量抓取用。按时间倒序翻页，遇到「比它更早的记录」就停，
    因为后面全是已经抓过的旧成绩。返回的列表里只保留本次新抓的。

    ★ 性能：不再逐页串行。
      先用第 1 页拿到 count，算出总页数，再分批发并发请求。
      增量模式（有 since_ts）仍然串行 —— 因为它要「遇到旧记录就停」，
      并发跳页会越过停止点、抓到多余数据。
    """
    # ---- 第一页：拿 count，决定要不要并发 ----
    #   ★ 这一页必须快速失败。以前每次重试都可能拖满 max_wait=45 秒，
    #     串行 3 次就是两分多钟，进度条停在「2/5」纹丝不动，
    #     用户只能等到整体超时。现在单页 20 秒封顶、最多试 2 次。
    first = None
    fail_streak = 0
    while True:
        try:
            if fail_streak:
                report_progress(0, 0, f'{RC[rc]} 重试第 {fail_streak} 次…',
                                diff_idx=diff_idx, diff_n=diff_n, label=RC[rc])
            first = get_json_resilient(_page_url(api, rc, 1, sort), cookie,
                                       site=site, max_wait=15)
            break
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                # ★ 国服对「会话无效」回的是 400，不是 401。
                #   实测：未登录请求 /webapi/score/song/me/all 返回 HTTP 400。
                #   以前只认 401/403，400 会被当成普通失败重试再丢弃，
                #   最后报「扫码过期」这种指向不明的话。
                detail = ''
                try:
                    detail = e.read().decode('utf-8', 'replace')[:120]
                except Exception:
                    pass
                print(f'  [{RC[rc]}] 登录状态失效（HTTP {e.code}）'
                      + (f'：{detail}' if detail else ''))
                raise AuthExpired(
                    '会话失效（HTTP %d）%s，服务器不认这次登录'
                    % (e.code, ('，服务器返回 ' + detail) if detail else '')) from None
            fail_streak += 1
            if fail_streak >= 2:
                print(f'  [{RC[rc]}] 第 1 页连续失败，跳过这一档（HTTP {e.code}）')
                raise DiffUnavailable(f'{RC[rc]} 档请求失败（HTTP {e.code}）') from None
            time.sleep(1.5 * fail_streak)
        except AuthExpired:
            raise
        except Exception as e:
            fail_streak += 1
            if fail_streak >= 2:
                print(f'  [{RC[rc]}] 第 1 页连续失败，跳过这一档（{type(e).__name__}）')
                raise DiffUnavailable(
                    f'{RC[rc]} 档请求失败（{type(e).__name__}）') from None
            time.sleep(1.5 * fail_streak)

    val = first.get('value') if isinstance(first, dict) else None
    if not val:
        return [], 0
    total = int(val.get('count') or 0)
    first_recs = val.get('scores') or []
    if not first_recs:
        return [], total

    # ---- 增量模式：串行翻，遇到旧记录就停 ----
    if since_ts:
        out, page, streak = [], 1, 0
        lst = first_recs
        while True:
            fresh = [r for r in lst if int(r.get('time_played') or 0) > since_ts]
            out.extend(fresh)
            if len(fresh) < len(lst):
                if verbose:
                    print(f'  [{RC[rc]}] page {page} 遇到已抓过的成绩，增量结束'
                          f'（本页新增 {len(fresh)}）')
                break
            if len(lst) < 10 or page > 400:
                break
            page += 1
            time.sleep(pause)
            try:
                data = get_json_resilient(_page_url(api, rc, page, sort),
                                          cookie, site=site)
                streak = 0
            except urllib.error.HTTPError as e:
                if e.code in (400, 401, 403):
                    raise AuthExpired(
                        f'会话失效（HTTP {e.code}），服务器不认这次登录') from None
                streak += 1
                if streak >= 3:
                    break
                continue
            except Exception:
                streak += 1
                if streak >= 3:
                    break
                continue
            v = data.get('value') if isinstance(data, dict) else None
            lst = (v or {}).get('scores') or []
            if not lst:
                break
        return out, total

    # ---- 全量模式：并发翻完 ----
    # 每页 10 条，按 count 估出总页数（多留一页以防边界）
    est_pages = max(1, (total + 9) // 10 + 1)
    est_pages = min(est_pages, 400)

    out = list(first_recs)
    remaining = list(range(2, est_pages + 1))
    batch_size = 24          # 一次发几页（进度更新更平滑）
    got_pages = 1
    report_progress(len(out), total, f'{RC[rc]} 第 1 页',
                    diff_idx=diff_idx, diff_n=diff_n, label=RC[rc])
    while remaining:
        chunk, remaining = remaining[:batch_size], remaining[batch_size:]
        if verbose:
            print(f'  [{RC[rc]}] 抓取第 {chunk[0]}~{chunk[-1]} 页…')
        res = _fetch_range(cookie, rc, api, site, chunk, sort=sort, verbose=verbose)
        empty = False
        for pg, recs in res:
            if recs:
                out.extend(recs)
                got_pages += 1
            else:
                empty = True
        # 整批都空说明已经到底，不用再翻
        if empty and not any(recs for _, recs in res):
            break
        report_progress(len(out), total, f'{RC[rc]} 已抓 {got_pages} 页',
                        diff_idx=diff_idx, diff_n=diff_n, label=RC[rc])
        if verbose:
            print(f'  [{RC[rc]}] 已抓 {len(out)} 条…')
    return out, total


def fetch_all(cookie, difficulties=(0, 1, 2, 3, 4), pause=0.3, verbose=True,
              api='https://webapi.lowiro.com', site='https://arcaea.lowiro.com',
              verify=True, existing=None, incremental=True):
    """逐难度抓取成绩。

    排序用 sort=date（按成绩取得时间倒序），不用 sort=score：
      * score 会大量并列，翻页时同分记录的相对顺序不稳定，
        个别谱面会被跳过 —— 实测 FTR 接口 count=557，
        按分数翻完只有 551 个不同谱面，漏掉 hypervision / ignition /
        ignotus / morningloom 的 FTR。
      * time_played 是毫秒级时间戳，基本不会并列，翻页顺序稳定，一次就能抓全。

    incremental=True 且给了 existing（上次的完整记录）时：
      接口不支持按时间过滤，所以按时间倒序翻页，遇到比「上次最新时间」
      更早的记录就停 —— 只抓新成绩，省掉绝大部分请求。
      第一次没有 existing 就全量抓，之后每次都很快。
    """
    # 上次抓到的最新时间戳（毫秒）。只有全量抓过才用它做增量。
    last_ts = None
    if incremental and existing:
        ts = [int(r.get('time_played') or 0) for r in existing]
        last_ts = max(ts) if ts else None
        if verbose and last_ts:
            when = datetime.datetime.fromtimestamp(
                last_ts / 1000).strftime('%Y-%m-%d %H:%M')
            print(f'增量模式：只抓 {when} 之后的新成绩（已有 {len(existing)} 条）')
        elif verbose:
            print('增量模式：上次没有时间戳记录，改为全量抓取')

    # 已有的最佳成绩，按 (song_id, difficulty) 索引，用于合并
    prev = {}
    if existing:
        for r in existing:
            k = (r.get('song_id'), int(r.get('difficulty', -1)))
            old = prev.get(k)
            if old is None or int(r.get('score') or 0) > int(old.get('score') or 0):
                prev[k] = r

    new_recs, pages = [], {}
    n_diff = len(difficulties)
    failed = []
    report_phase('正在抓取第一档成绩…')
    for idx, rc in enumerate(difficulties, 1):
        if verbose:
            print(f'  ── 进度 {idx}/{n_diff}：{RC[rc]} ──')
        try:
            batch, total = _fetch_one_pass(cookie, rc, api, site, sort='date',
                                           pause=pause, verbose=verbose,
                                           since_ts=last_ts,
                                           diff_idx=idx, diff_n=n_diff)
        except AuthExpired:
            raise
        except DiffUnavailable as e:
            # 这一档整个抓不到：记下来，继续抓后面的档，
            # 别因为一档失败就把整次抓取作废（那样已有的成绩也白抓了）。
            failed.append((RC[rc], str(e)))
            pages[rc] = {'count': None, 'got': 0, 'failed': True,
                         'reason': str(e)}
            report_progress(idx, n_diff, f'{RC[rc]} 失败，跳过',
                            diff_idx=idx, diff_n=n_diff, label=RC[rc])
            continue
        best = {}
        for r in batch:
            sid = r['song_id']
            old = best.get(sid)
            if old is None or int(r['score']) > int(old['score']):
                best[sid] = r
        got = len(best)
        if verbose:
            label = '新增' if last_ts else '抓到'
            print(f'  [{RC[rc]}] count={total}，{label} {len(batch)} 条 / '
                  f'{got} 个谱面')
        if not last_ts and total and got < total and verbose:
            print(f'  [{RC[rc]}] 注意：仍缺 {total - got} 条')
        new_recs.extend(best.values())
        pages[rc] = {'count': total, 'got': got}
        report_progress(idx, n_diff, f'完成 {RC[rc]}',
                        diff_idx=idx, diff_n=n_diff, label=RC[rc])

    # 合并：旧记录打底，新记录覆盖（分数更高才覆盖）
    if prev:
        merged = dict(prev)
        for r in new_recs:
            k = (r.get('song_id'), int(r.get('difficulty', -1)))
            old = merged.get(k)
            if old is None or int(r.get('score') or 0) > int(old.get('score') or 0):
                merged[k] = r
        records = list(merged.values())
        if verbose:
            print(f'  合并后共 {len(records)} 条（本次新增 '
                  f'{len(records) - len(prev)} 个谱面/成绩）')
    else:
        records = new_recs
    if failed:
        names = '、'.join(n for n, _ in failed)
        print(f'⚠ 有 {len(failed)} 个难度没抓到：{names}')
        print(f'  ▶ 这些难度的成绩会缺失，稍后重新点一次「更新成绩」即可补上。')
    return records, pages


# ---------------------------------------------------------------
# 官方 PTT 校对
#   抓取靠翻页 + 重试，网络抖动时可能整页/整档没拿到，
#   而「少抓了一部分成绩」从数据本身看不出来（条数少了也像正常账号）。
#   官方 PTT 由全部最佳成绩算出，所以抓完后用查分站同款公式
#   （B50 + 最近 10：(Σ前50 + Σ前10) / 60）重算一遍，
#   和官方 PTT 对不上就说明有漏抓，自动改成全量重抓。
# ---------------------------------------------------------------
PTT_TOLERANCE = 0.02


def ptt_of(constant, score, notes):
    """单张谱面能贡献的 PTT。与网页端 scoreToPtt 口径一致：
    MAX（分数 = 1e7 + 物量）恒为 定数 + 2.2；5.9e6 以下不计。"""
    max_score = 10000000 + notes
    if score >= max_score:
        return constant + 2.2
    if score < 5900000:
        return 0.0
    base = max(min(constant + (score - 9600000) / 200000, constant + 2),
               constant + (score - 9500000) / 300000, 0.0)
    return base + 0.2


def _songs_path():
    """曲库 data/songs.json：打包后在内置资源里，源码运行在 ROOT 下。"""
    if getattr(sys, 'frozen', False):
        bundle = getattr(sys, '_MEIPASS', ROOT)
        if os.path.basename(bundle) == 'tools':
            bundle = os.path.dirname(bundle)
    else:
        bundle = ROOT
    for p in (os.path.join(ROOT, 'data', 'songs.json'),
              os.path.join(bundle, 'data', 'songs.json')):
        if os.path.isfile(p):
            return p
    return None


def compute_site_ptt(recs):
    """用抓到的成绩按查分站口径重算 PTT（B50：(Σ前50 + Σ前10) / 60）。"""
    path = _songs_path()
    if not path or not recs:
        return None
    try:
        songs = json.load(open(path, encoding='utf-8'))['songs']
    except Exception:
        return None
    index = {}
    for s in songs:
        for d in s.get('diff') or []:
            index[(s.get('jacket'), d.get('rc'))] = (float(d.get('const') or 0),
                                                     int(d.get('notes') or 0))
    best = {}
    for r in recs:
        try:
            key = (r.get('song_id'), int(r.get('difficulty', -1)))
            hit = index.get(key)
            if not hit:
                continue
            sc = int(r.get('score') or 0)
            if sc <= 0:
                continue
            old = best.get(key)
            if old is None or sc > old[0]:
                best[key] = (sc, hit[0], hit[1])
        except Exception:
            continue
    vals = sorted((ptt_of(c, sc, notes) for sc, c, notes in best.values()),
                  reverse=True)
    vals = [v for v in vals if v > 0]
    if not vals:
        return 0.0
    return (sum(vals[:50]) + sum(vals[:10])) / 60.0


def _ptt_from_value(v):
    """从接口返回值里取 PTT。接口可能直接给数字，也可能包一层对象。
    有的接口按 ×10 返回（133.43），超过 20 的一律当 ×10。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
    elif isinstance(v, dict):
        for k in ('rating', 'potential', 'ptt', 'userRating', 'user_rating',
                  'user_potential', 'current_rating', 'value'):
            if k in v:
                got = _ptt_from_value(v[k])
                if got is not None:
                    return got
        # 字段名不完全一致时，按关键字再找一层（例如 "user_potential"）
        for k, vv in v.items():
            kl = str(k).lower()
            if any(t in kl for t in ('rating', 'potential', 'ptt')):
                got = _ptt_from_value(vv)
                if got is not None:
                    return got
        return None
    else:
        return None
    if x > 20:
        x /= 10.0
    return x


def fetch_rating_value(cookie, api, site):
    """读 /webapi/score/rating/me 的 value。

    返回形如
        {'rating': 12.34,
         'best_rated_scores':   [...B30...],
         'recent_rated_scores': [...最近 10 条...]}
    每个元素带 song_id / difficulty / score / rating（逐谱结算 PTT），
    未收录谱面的定数就是靠这个 rating 反推的。
    失败返回 None，不影响抓取。
    """
    try:
        data = get_json_resilient(api + '/webapi/score/rating/me', cookie,
                                  site=site, max_wait=20)
    except Exception as e:
        print('  ! 读取官方 PTT / 逐谱 PTT 失败（%s）' % type(e).__name__)
        return None
    return data.get('value') if isinstance(data, dict) else None


def get_official_ptt(cookie, api, site, value=None):
    """读官方 PTT（/webapi/score/rating/me）。失败就返回 None，不影响抓取。"""
    val = value if value is not None else fetch_rating_value(cookie, api, site)
    if val is None:
        return None
    ptt = _ptt_from_value(val)
    if ptt is None:
        print('  ! 官方 PTT 接口返回了无法识别的结构，跳过校对')
    return ptt


def summarize_ratings(val):
    """打印逐谱 PTT 的可用情况（排查「未收录谱面反推定数」用）。"""
    if not isinstance(val, dict):
        return 0
    best = val.get('best_rated_scores') or []
    recent = val.get('recent_rated_scores') or []
    n = len(best) + len(recent)
    if n:
        first = (best or recent)[0]
        keys = sorted(first.keys()) if isinstance(first, dict) else []
        print('  ✓ 逐谱 PTT：best %d 条 / recent %d 条（字段：%s）'
              % (len(best), len(recent), ', '.join(keys[:10])))
    return n


def verify_and_refetch(cookie, diffs, recs, pages, official_ptt, api, site,
                       fetch_all_func=fetch_all):
    """PTT 校对：算出来的 PTT 和官方不一致，就全量重抓一次。

    只在抓了全部难度时才比较（只抓部分难度时算出来天然偏低）。
    返回 (recs, pages, calc_ptt, refetched)。
    """
    calc_ptt = compute_site_ptt(recs)
    if official_ptt is None or calc_ptt is None or set(diffs) < {0, 1, 2, 3, 4}:
        return recs, pages, calc_ptt, False
    print('  查分站口径 PTT：%.3f（官方 %.3f）' % (calc_ptt, official_ptt))
    if abs(round(calc_ptt, 3) - official_ptt) <= PTT_TOLERANCE:
        return recs, pages, calc_ptt, False

    print('  ⚠ PTT 与官方不一致（差 %+.3f），可能有成绩没抓到，改为全量重抓…'
          % (calc_ptt - official_ptt))
    report_phase('PTT 校对不一致，正在全量重抓…')
    try:
        recs2, pages2 = fetch_all_func(cookie, diffs, api=api, site=site,
                                       existing=None, incremental=False)
    except Exception as e:
        print('  ! 全量重抓失败（%s: %s），保留本次数据'
              % (type(e).__name__, e))
        return recs, pages, calc_ptt, False
    calc2 = compute_site_ptt(recs2)
    if calc2 is not None and abs(round(calc2, 3) - official_ptt) <= PTT_TOLERANCE:
        print('  ✓ 全量重抓后 PTT 一致：%.3f' % calc2)
    else:
        print('  ! 全量重抓后仍对不上（%.3f vs 官方 %.3f）'
              % (calc2 if calc2 is not None else 0, official_ptt))
    # 谁更接近官方就用谁，避免重抓时又漏页反而变差
    if calc2 is not None and abs(calc2 - official_ptt) < abs(calc_ptt - official_ptt):
        recs, pages, calc_ptt = recs2, pages2, calc2
    return recs, pages, calc_ptt, True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--server', choices=list(SERVERS), default='global',
                    help='global=国际服，cn=国服')
    ap.add_argument('--out', default=None)
    ap.add_argument('--no-browser', action='store_true')
    ap.add_argument('--difficulty', default='0,1,2,3,4')
    ap.add_argument('--full', action='store_true',
                    help='强制全量重抓（默认已有数据时只抓新成绩）')
    a = ap.parse_args()

    srv = SERVERS[a.server]
    out = a.out or os.path.join(ROOT, 'data', 'players', srv['out'])
    print(f"=== 抓取 {srv['label']}（{srv['api']}）===")

    # 读上次的结果，用于增量抓取
    existing = None
    prev_fetched_at = None
    if os.path.isfile(out) and not a.full:
        try:
            old = json.load(open(out, encoding='utf-8'))
            existing = old.get('records') or []
            prev_fetched_at = old.get('fetchedAt')
            if existing:
                print(f'已有 {len(existing)} 条记录'
                      f'（上次抓取于 {time.strftime("%Y-%m-%d %H:%M", time.localtime(prev_fetched_at)) if prev_fetched_at else "未知"}）')
        except Exception as e:
            print(f'读取旧数据失败（改为全量）：{e}')
            existing = None
    elif a.full:
        print('--full：强制全量重抓')

    cookie = None
    try:
        cookie = build_cookie(srv['host_filter'], api=srv['api'], site=srv['site'])
    except urllib.error.HTTPError as e:
        hint = ''
        if e.code in (502, 503, 504):
            hint = ('\n  国服登录接口网关超时（服务器繁忙），不是你的问题。'
                    '\n  稍后重试即可；如果一直这样，可以在浏览器里打开 '
                    + srv['site'] + ' 确认能正常登录。')
        elif e.code in (401, 403):
            hint = '\n  登录态无效，请重新在浏览器登录 ' + srv['site'] + ' 后再试。'
        print(f'无法获取登录状态：HTTP {e.code} {e.reason}{hint}')
        return 2
    diffs = [int(x) for x in a.difficulty.split(',') if x.strip() != '']

    # 先验证会话，对应官网前端的 oauthLogin 之后那次 G0.me()（GET /auth/me）。
    # 提前探一次能在抓取前就发现「会话没建立」，不用翻了几十页才报错。
    player_name = ''                     # 抓不到就留空，前端回退到默认名
    if cookie:
        report_phase('正在验证登录会话…')
        try:
            who = get_json_resilient(srv['api'] + '/webapi/user/me', cookie,
                                     site=srv['site'], max_wait=20)
            val = who.get('value') if isinstance(who, dict) else None
            if isinstance(val, dict):
                player_name = val.get('name') or val.get('display_name') or ''
            print('  ✓ 会话有效' + ('（%s）' % player_name if player_name else ''))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                detail = ''
                try:
                    detail = e.read().decode('utf-8', 'replace')[:120]
                except Exception:
                    pass
                print(f'  ✗ 会话无效（HTTP {e.code}）'
                      + (f'：{detail}' if detail else '：服务器不认这次扫码得到的会话'))
                print('  ▶ 请重新点「国服登录」扫码，扫完立刻点「更新成绩」。')
                return 6
            print(f'  ! 会话验证返回 HTTP {e.code}，继续尝试抓取…')
        except Exception as e:
            print('  ! 会话验证未通过（%s），继续尝试抓取…' % type(e).__name__)
    # 官方 PTT：抓取结束后用来检查有没有漏抓（漏抓时算出来的 PTT 会偏低）
    # 同一次请求里还带回了逐谱结算 PTT（best/recent），用于未收录谱面反推定数
    official_ptt = None
    ratings = None
    if cookie:
        report_phase('正在读取官方 PTT…')
        ratings = fetch_rating_value(cookie, srv['api'], srv['site'])
        official_ptt = get_official_ptt(cookie, srv['api'], srv['site'], ratings)
        if official_ptt is not None:
            print('  ✓ 官方 PTT：%.3f' % official_ptt)
        summarize_ratings(ratings)
    try:
        recs, pages = fetch_all(cookie, diffs, api=srv['api'], site=srv['site'],
                                existing=existing, incremental=not a.full)
    except AuthExpired as e:
        # 会话没被服务器认可。这时「扫码过期」是合理推断，
        # 但要说清这是认证问题，而不是「账号没有成绩」。
        print(f'抓取中断：{e}')
        print('  ▶ 登录会话未被服务器接受（不是「没有成绩」）。')
        print('  ▶ 请在网页里重新扫码登录后重试。')
        return 4
    except urllib.error.HTTPError as e:
        # 走到这里说明所有重试都失败了，多半是服务器临时故障
        hint = ''
        if e.code in (502, 503, 504):
            hint = ('\n  这是服务器网关超时/过载，不是你的账号问题。'
                    '\n  过几分钟再点一次「更新成绩」通常就好了。')
        elif e.code in (401, 403):
            hint = ('\n  登录状态已失效，请重新在浏览器里登录 Arcaea 官网'
                    '（国服：arcaea.xd.cn）。')
        print(f'抓取中断：HTTP {e.code} {e.reason}{hint}')
        return 2
    except Exception as e:
        print(f'抓取中断：{type(e).__name__}: {e}')
        return 2

    # ---- 校对 PTT ----
    # 官方 PTT 来自全部最佳成绩；如果抓到的成绩算出来的 PTT 明显偏低，
    # 说明网络抖动静默漏掉了整页/整档成绩，自动全量重抓一次。
    recs, pages, calc_ptt, _refetched = verify_and_refetch(
        cookie, diffs, recs, pages, official_ptt, srv['api'], srv['site'])

    # 这次抓到的最新时间戳，下次增量就用它
    latest_ts = max((int(r.get('time_played') or 0) for r in recs), default=0)

    # 一条都没抓到：不能当成功，也不能一律甩给「扫码过期」。
    if not recs:
        all_failed = pages and all(
            isinstance(v, dict) and v.get('failed') for v in pages.values())
        if all_failed:
            # 每一档都是请求本身失败（超时/网关错误），跟登录状态无关。
            detail = '、'.join(sorted({v.get('reason') or ''
                                      for v in pages.values() if v.get('reason')})) or '网络请求失败'
            print('所有难度都请求失败，没有拿到任何数据。')
            print(f'  ▶ 原因：{detail}')
            print('  ▶ 这是网络/服务器的问题，不是登录失效，不用重新扫码。')
            print('  ▶ 稍等一会儿再点一次「更新成绩」即可。')
            return 5
        print('没有抓到任何成绩。')
        print('  ▶ 服务器返回的成绩数是 0，说明这次会话可能不是一个有成绩的账号。')
        print('  ▶ 请确认扫码登录的是已经玩过的账号。')
        return 3

    if a.no_browser is False:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'fetchedAt': int(time.time()), 'server': a.server,
                       'playerName': player_name,
                       'officialPtt': official_ptt,
                       'calcPtt': calc_ptt,
                       # 逐谱结算 PTT（/webapi/score/rating/me 原样保存）：
                       # 未收录谱面用它反推定数 / 等级
                       'ratings': ratings,
                       'difficulties': diffs, 'count': len(recs),
                       # 下次增量抓取的起点（毫秒级时间戳）
                       'latestTimePlayed': latest_ts,
                       'records': recs},
                      f, ensure_ascii=False, indent=1)
        print(f'写入 {out}（{len(recs)} 条）')
    print(f'合计 {len(recs)} 条')
    return 0


if __name__ == '__main__':
    sys.exit(main())
