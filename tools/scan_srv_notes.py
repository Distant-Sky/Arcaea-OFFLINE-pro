"""扫描全库的服务器额外物量，写入 songs.json 的 srvNotes 字段。

原理（已实测确认）：
    全 MAX 玩家（score = 1e7 + 正常物量）的 below_max = 服务器额外物量
    验证：Designant. BYD 全MAX玩家 score=10002184 且 below_max=118 = 2302-2184 ✔

    本账号的非 MAX 记录不能用：below_max = 额外物量 + 玩家自己的扣分。

判定：
    below_max == 0            → 正常，srvNotes = notes
    below_max > 0 且 < 1e7    → 异常，srvNotes = notes + below_max
    取不到榜单/无全MAX玩家     → 保持 notes（无证据不下结论）
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from fetch_official_scores import build_cookie, get_json

PM = 10000000
BASE = 'https://webapi.lowiro.com'
SITE = 'https://arcaea.lowiro.com'
RC = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}
CACHE = os.path.join(ROOT, 'data', 'players', 'srv_notes_cache.json')


def apply_cache():
    """把缓存里的结果写回 songs.json（可单独运行，不必等扫描跑完）。"""
    sp = os.path.join(ROOT, 'data', 'songs.json')
    if not os.path.exists(CACHE):
        print('没有缓存，先跑扫描')
        return 0
    cache = json.load(open(CACHE, encoding='utf-8'))
    # 重新读一遍，拿到最新内容与 meta
    raw = json.load(open(sp, encoding='utf-8'))
    songs = raw['songs']

    n = 0
    for s in songs:
        for d in s['diff']:
            key = f'{s.get("jacket")}|{d["rc"]}'
            if key not in cache:
                # 还没扫到这张：保持原样，不要误删已有结论
                continue
            v = cache[key]
            if v is not None and 0 < v < PM:
                d['srvNotes'] = d['notes'] + v
                d['srvExtra'] = v
                n += 1
            else:
                # 扫过且无异常（或无法判定）：清掉过期字段
                d.pop('srvNotes', None)
                d.pop('srvExtra', None)

    bak = sp + '.bak'
    if not os.path.exists(bak):
        import shutil
        shutil.copy2(sp, bak)
    tmp = sp + '.tmp'
    json.dump({'meta': raw['meta'], 'songs': songs}, open(tmp, 'w', encoding='utf-8'),
              ensure_ascii=False)
    os.replace(tmp, sp)
    print(f'已写回 songs.json：{n} 张谱面带异常物量')
    return n


def main():
    # build_cookie() 的默认服务器是国服（xd.cn）；这个脚本查的是国际服 AOL，
    # cookie 必须显式按 lowiro 会话取，并用同一套国际服接口校验。
    cookie = build_cookie('lowiro', api=BASE, site=SITE)
    songs = json.load(open(os.path.join(ROOT, 'data', 'songs.json'), encoding='utf-8'))['songs']

    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(open(CACHE, encoding='utf-8'))

    charts = []
    for s in songs:
        for d in s['diff']:
            if d['notes'] > 0:
                charts.append((s.get('jacket'), d['rc'], d['notes'], s['idx'], s['title']))

    print(f'待处理 {len(charts)} 张，已有缓存 {len(cache)} 张')
    t0 = time.time()
    for i, (sid, rc, notes, idx, title) in enumerate(charts):
        key = f'{sid}|{rc}'
        if key in cache:
            continue
        try:
            rows = get_json(f'{BASE}/webapi/score/song?song_id={sid}'
                            f'&difficulty={rc}&limit=10', cookie, timeout=12, retries=1,
                            site=SITE).get('value') or []
        except Exception:
            cache[key] = None
            continue
        full_max = [r for r in rows if r['score'] == PM + notes]
        if full_max:
            bms = [r['score_below_max'] for r in full_max]
            cache[key] = max(bms)              # 所有全MAX记录应一致
        else:
            cache[key] = None                  # 无全MAX玩家，无法判定
        if i % 50 == 0:
            el = time.time() - t0
            print(f'  [{i}/{len(charts)}] 用时{el:.0f}s  缓存{len(cache)}', flush=True)
        # 每张都落盘：随时中断都不丢进度（先写临时文件再替换，避免半截文件）
        tmp = CACHE + '.tmp'
        json.dump(cache, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
        os.replace(tmp, CACHE)

    json.dump(cache, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False)

    # 汇总
    anom = []
    unknown = 0
    for (sid, rc, notes, idx, title) in charts:
        v = cache.get(f'{sid}|{rc}')
        if v is None:
            unknown += 1
            continue
        if v > 0:
            anom.append((v, title, rc, notes, notes + v))

    # 写回 songs.json（也可随时单独运行 apply_cache()）
    apply_cache()

    anom.sort(key=lambda x: -x[0])
    print()
    print(f'全库 {len(charts)} 张：异常 {len(anom)} 张，正常 {len(charts) - len(anom) - unknown} 张，'
          f'无法判定 {unknown} 张')
    print()
    print(f'{"曲目":34s} {"难度":4s} {"物量":>6s} {"额外":>5s} {"服务器":>7s}')
    print('-' * 62)
    for v, title, rc, notes, srv in anom:
        print(f'{title[:34]:34s} {RC[rc]:4s} {notes:6d} {v:5d} {srv:7d}')
    print()
    print('异常清单已写入 songs.json 的 srvNotes/srvExtra 字段')


if __name__ == '__main__':
    import sys
    if '--apply' in sys.argv:
        apply_cache()
    else:
        main()