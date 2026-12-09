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
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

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
    import uuid

    # 手工拼 multipart/form-data（标准库没有直接的 FormData）
    boundary = '----XDLogin' + uuid.uuid4().hex
    fields = {'login_provider': 'xd', 'mac_key': mac_key, 'kid': kid}
    parts = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n')
    payload = (''.join(parts) + f'--{boundary}--\r\n').encode('utf-8')

    url = f'{api}/authapi/auth/login/oauth/taptap'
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
    # 从 Set-Cookie 里捞 sid
    sid = None
    for c in ck:
        for piece in c.split(';'):
            kv = piece.strip().split('=', 1)
            if len(kv) == 2 and kv[0] in ('sid', 'ctrcode'):
                if kv[0] == 'sid':
                    sid = kv[1]
    if not sid:
        # 有些情况 sid 在响应 JSON 里而不是 Set-Cookie
        try:
            j = json.loads(raw)
            v = j.get('value') if isinstance(j, dict) else None
            for src in (j, v):
                if isinstance(src, dict) and src.get('sid'):
                    return f'sid={src["sid"]}'
        except Exception:
            pass
        raise SystemExit(
            '登录接口返回成功，但没下发会话 cookie。\n'
            f'  服务器返回：{raw[:200]}\n'
            '  ▶ 请重新扫码；若持续出现，请反馈这段内容。')
    return f'sid={sid}'


def build_cookie(host_filter='lowiro', api=None, site=None):
    """取登录态。优先用网页扫码交过来的 kid/macKey，其次读本地浏览器。

    ★ 读浏览器时会把「所有浏览器 × 所有 profile」都试一遍：
      用户常常是 Edge/Chrome 里登着，而机器上另装了没登录的 QQBrowser。
      旧实现只取第一个存在的浏览器目录，就会误报「没登录」。
    """
    kid = os.environ.get('XD_KID')
    mac = os.environ.get('XD_MACKEY')
    if kid and mac:
        report_phase('正在用扫码凭证换取登录会话…')
        print('  · 使用网页扫码得到的凭证换取会话…')
        return exchange_xd_session(api or 'https://arcaea.xd.cn',
                                   site or 'https://arcaea.xd.cn', kid, mac)

    # 网页里填了账号密码，服务端已经换成会话，直接用它
    direct = (os.environ.get('LOWIRO_COOKIE') or '').strip()
    if direct:
        report_phase('已通过账号登录，正在准备抓取…')
        print('  · 使用网页登录得到的会话…')
        return direct

    from lowiro_cookies import find_sid_cookie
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
        return cookie

    # 根据失败原因给出针对性建议 —— 别让用户对着「没找到 sid」猜
    if source.startswith('V20:'):
        raise SystemExit(
            f'读到了浏览器数据，但它是 v20 加密，外部程序无法解密（{source[4:]}）。\n'
            '  这是 Edge/Chrome 新的安全限制，不是你的问题。\n\n'
            '  ▶ 请改用 TapTap 扫码登录：\n'
            '     在网页里点「国服登录」，用 TapTap App 扫一下即可，\n'
            '     完全不需要读浏览器数据。')
    if source == 'LOCKED':
        raise SystemExit(
            '浏览器的登录数据正被占用，且没能取得读取权限。\n\n'
            '  ▶ 最简单的办法是用 TapTap 扫码登录（不用管浏览器）。\n'
            '  ▶ 或者完全退出浏览器后重试。')
    raise SystemExit(
        f'没有在任何浏览器里找到 {host_filter} 的登录状态。\n'
        '  请用下面的任一方式登录：\n'
        '    1. 在网页里用 TapTap App 扫码登录（推荐，不用管浏览器）\n'
        '    2. 在浏览器里登录对应的 Arcaea 官网\n'
        '       （国服 arcaea.xd.cn / 国际服 arcaea.lowiro.com）\n'
        '    3. 自定义浏览器目录时，可用环境变量 QQBROWSER_USER_DATA 指定')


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
    req = urllib.request.Request(url, headers={
        'Cookie': cookie,
        'User-Agent': UA,
        'Accept': 'application/json',
        'Referer': site + '/zh/profile/scores',
        'Origin': site,
    })
    last = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8'))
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

    退避从 0.8 秒起步（不再从 2 秒起）：现在是无头并发抓取，
    单个请求 12 秒还没回就说明这一页基本废了，早点重发比干等更快。
    上限 45 秒也够覆盖网关的短暂拥塞，不必等到 90 秒。
    """
    deadline = time.time() + max_wait
    delay = 0.8
    attempt = 0
    while True:
        attempt += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={
                    'Cookie': cookie,
                    'User-Agent': UA,
                    'Accept': 'application/json',
                    'Referer': site + '/zh/profile/scores',
                    'Origin': site,
            }), timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code in (502, 503, 504) and time.time() < deadline:
                if attempt <= 3:
                    print(f'    网关 {e.code}，{delay:.1f}s 后重试（第 {attempt} 次）…')
                time.sleep(delay)
                delay = min(delay * 1.6, 8)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if time.time() < deadline:
                if attempt <= 3:
                    print(f'    网络异常（{type(e).__name__}），{delay:.1f}s 后重试…')
                time.sleep(delay)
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
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = []

    def one(pg):
        url = _page_url(api, rc, pg, sort)
        try:
            data = get_json_resilient(url, cookie, site=site)
        except Exception:
            return pg, None
        val = data.get('value') if isinstance(data, dict) else None
        if not val:
            return pg, []
        return pg, (val.get('scores') or [])

    done = 0
    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(pages)))) as ex:
        futs = {ex.submit(one, pg): pg for pg in pages}
        for fut in as_completed(futs):
            pg, recs = fut.result()
            done += 1
            if progress:
                progress(done, len(pages))
            if recs is None:               # 这一页彻底失败
                continue
            results.append((pg, recs))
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
    first = None
    fail_streak = 0
    while True:
        try:
            first = get_json_resilient(_page_url(api, rc, 1, sort), cookie, site=site)
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                if verbose:
                    print(f'  [{RC[rc]}] 登录状态失效（HTTP {e.code}），停止抓取这一档')
                return [], 0
            fail_streak += 1
            if fail_streak >= 3:
                if verbose:
                    print(f'  [{RC[rc]}] 第 1 页连续失败，跳过这一档（HTTP {e.code}）')
                return [], 0
            time.sleep(2 * fail_streak)
        except Exception as e:
            fail_streak += 1
            if fail_streak >= 3:
                if verbose:
                    print(f'  [{RC[rc]}] 第 1 页连续失败，跳过这一档（{type(e).__name__}）')
                return [], 0
            time.sleep(2 * fail_streak)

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
    batch_size = 16          # 一次发几页（进度更新更平滑）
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
            import datetime
            when = datetime.datetime.fromtimestamp(last_ts / 1000).strftime('%Y-%m-%d %H:%M')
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
    report_phase('正在抓取第一档成绩…')
    for idx, rc in enumerate(difficulties, 1):
        if verbose:
            print(f'  ── 进度 {idx}/{n_diff}：{RC[rc]} ──')
        batch, total = _fetch_one_pass(cookie, rc, api, site, sort='date',
                                       pause=pause, verbose=verbose,
                                       since_ts=last_ts,
                                       diff_idx=idx, diff_n=n_diff)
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
    return records, pages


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
    try:
        recs, pages = fetch_all(cookie, diffs, api=srv['api'], site=srv['site'],
                                existing=existing, incremental=not a.full)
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

    # 这次抓到的最新时间戳，下次增量就用它
    latest_ts = max((int(r.get('time_played') or 0) for r in recs), default=0)

    if recs and a.no_browser is False:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, 'w', encoding='utf-8') as f:
            json.dump({'fetchedAt': int(time.time()), 'server': a.server,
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
