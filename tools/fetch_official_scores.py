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

    国服流程（见官网 bundle）：
        POST /authapi/auth/login/exchange   { kid, mac_key }
    成功后会下发 sid cookie，之后就能正常调 /webapi/... 接口。
    """
    body = urllib.parse.urlencode({'kid': kid, 'mac_key': mac_key}).encode()
    req = urllib.request.Request(f'{api}/authapi/auth/login/exchange', data=body,
                                 method='POST', headers={
        'Content-Type': 'application/x-www-form-urlencoded',
        'User-Agent': UA,
        'Accept': 'application/json',
        'Referer': site + '/zh/login',
        'Origin': site,
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read().decode('utf-8', 'replace')
        ck = r.headers.get_all('Set-Cookie') or []
    # 从 Set-Cookie 里捞 sid
    sid = None
    for c in ck:
        for piece in c.split(';'):
            kv = piece.strip().split('=', 1)
            if len(kv) == 2 and kv[0] in ('sid', 'ctrcode'):
                if kv[0] == 'sid':
                    sid = kv[1]
    if not sid:
        raise SystemExit('会话交换成功但没拿到 sid：' + raw[:200])
    return f'sid={sid}'


def build_cookie(host_filter='lowiro', api=None, site=None):
    """取登录态。优先用网页扫码交过来的 kid/macKey，其次读本地浏览器。"""
    kid = os.environ.get('XD_KID')
    mac = os.environ.get('XD_MACKEY')
    if kid and mac:
        print('  · 使用网页扫码得到的凭证换取会话…')
        return exchange_xd_session(api or 'https://arcaea.xd.cn',
                                   site or 'https://arcaea.xd.cn', kid, mac)

    from lowiro_cookies import read_cookies, default_user_data
    ud = os.environ.get('QQBROWSER_USER_DATA') or default_user_data()
    if not ud:
        raise SystemExit('没有找到浏览器数据目录，无法读取登录状态；'
                         '请先用浏览器登录 Arcaea 官网，'
                         '或用环境变量 QQBROWSER_USER_DATA 指定浏览器目录')
    cookies = read_cookies(ud, host_filter=(host_filter,))
    if 'sid' not in cookies:
        raise SystemExit(f'没有在浏览器里找到 {host_filter} 的 sid（是否没登录？）')
    # 只带 lowiro 相关的，sid 是登录态
    keep = {k: v for k, v in cookies.items() if k in ('sid', 'ctrcode', 'lang')}
    return '; '.join(f'{k}={v}' for k, v in keep.items())


def get_json(url, cookie, timeout=15, retries=2, site='https://arcaea.lowiro.com'):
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


def _fetch_one_pass(cookie, rc, api, site, sort='score', pause=0.25, verbose=False,
                    since_ts=None):
    """完整翻一遍某个难度，返回 (记录列表, count)。

    since_ts：增量抓取用。按时间倒序翻页，遇到「比它更早的记录」就停，
    因为后面全是已经抓过的旧成绩。返回的列表里只保留本次新抓的。
    """
    out, page, total = [], 1, None
    while True:
        url = (f'{api}/webapi/score/song/me/all?'
               + urllib.parse.urlencode({"difficulty": rc, "page": page,
                                         "sort": sort, "term": ""}))
        try:
            data = get_json(url, cookie, site=site)
        except Exception as e:
            if verbose:
                print(f'  [{RC[rc]}] page {page} 请求失败: {e}')
            break
        val = data.get('value') if isinstance(data, dict) else None
        if not val:
            break
        if total is None:
            total = int(val.get('count') or 0)
        lst = val.get('scores') or []
        if not lst:
            break
        # 增量模式：本页有旧记录就只收新的，然后停
        if since_ts:
            fresh = [r for r in lst if int(r.get('time_played') or 0) > since_ts]
            out.extend(fresh)
            if len(fresh) < len(lst):
                if verbose:
                    print(f'  [{RC[rc]}] page {page} 遇到已抓过的成绩，增量结束'
                          f'（本页新增 {len(fresh)}）')
                break
        else:
            out.extend(lst)
        page += 1
        if len(lst) < 10 or page > 400:
            break
        time.sleep(pause)
    return out, total or 0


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
    for rc in difficulties:
        batch, total = _fetch_one_pass(cookie, rc, api, site, sort='date',
                                       pause=pause, verbose=verbose,
                                       since_ts=last_ts)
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

    cookie = build_cookie(srv['host_filter'], api=srv['api'], site=srv['site'])
    diffs = [int(x) for x in a.difficulty.split(',') if x.strip() != '']
    recs, pages = fetch_all(cookie, diffs, api=srv['api'], site=srv['site'],
                            existing=existing, incremental=not a.full)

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
