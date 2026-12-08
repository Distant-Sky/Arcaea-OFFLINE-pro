"""扫描所有谱面：用排行榜榜首（全 MAX 玩家）分数反读服务器物量，找出与曲库不符的谱面。

原理：
    全 MAX 玩家分数 = 1e7 + N_server（无扣分）
    → N_server = score - 1e7
    异常量 = N_server - 曲库物量
若榜首不是满分（无人 MAX），则无法反读，记为「无法判定」。

用法：
    python tools/scan_server_notes.py              # 全量扫描，写 data/players/server_notes.json
    python tools/scan_server_notes.py --limit 50   # 每个谱面取前 50 名以判断是否有全MAX
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from fetch_official_scores import build_cookie, get_json

BASE = 'https://webapi.lowiro.com'
RC = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=5)
    ap.add_argument('--pause', type=float, default=0.12)
    ap.add_argument('--resume', action='store_true', help='从已有结果继续')
    ap.add_argument('--max', type=int, default=0, help='只扫前 N 张（调试用）')
    ap.add_argument('--log', default='', help='把进度追加写进这个文件（后台运行时用）')
    a = ap.parse_args()

    def log(msg):
        print(msg, flush=True)
        if a.log:
            with open(a.log, 'a', encoding='utf-8') as lf:
                lf.write(msg + '\n')

    cookie = build_cookie()
    songs = json.load(open(os.path.join(ROOT, 'data', 'songs.json'), encoding='utf-8'))['songs']

    out_path = os.path.join(ROOT, 'data', 'players', 'server_notes.json')
    done = {}
    if a.resume and os.path.isfile(out_path):
        done = {f"{k}": v for k, v in json.load(open(out_path, encoding='utf-8')).get('charts', {}).items()}
        log(f'续跑：已有 {len(done)} 条')

    charts = []
    for s in songs:
        for d in s['diff']:
            charts.append({
                'song_id': s.get('jacket'), 'rc': d['rc'], 'notes': d['notes'],
                'title': s['title'], 'level': d['level'], 'constant': d['const'], 'idx': s['idx'],
            })

    # 跳过已用本账号 MAX 记录验证过的谱面（tools/verify_notes_from_own_max.py 产出）
    verdict_path = os.path.join(ROOT, 'data', 'players', 'note_verdicts.json')
    verified = set()
    if os.path.isfile(verdict_path):
        v = json.load(open(verdict_path, encoding='utf-8'))
        verified = set(v.get('verifiedOk', [])) | set(v.get('anomaly', []))
        before = len(charts)
        charts = [c for c in charts if f"{c['idx']}|{c['rc']}" not in verified]
        log(f'跳过本账号 MAX 已验证的谱面：{before - len(charts)} 张，剩余待查 {len(charts)} 张')

    results = {}
    n_ok = n_skip = n_anom = n_fail = 0
    t0 = time.time()
    todo = charts[:a.max] if a.max else charts
    for i, c in enumerate(todo):
        key = f"{c['song_id']}|{c['rc']}"
        if key in done:
            results[key] = done[key]
            continue
        try:
            d = get_json(f"{BASE}/webapi/score/song?song_id={c['song_id']}"
                         f"&difficulty={c['rc']}&limit={a.limit}", cookie)
            rows = d.get('value') or []
        except Exception as e:
            n_fail += 1
            results[key] = {**c, 'serverNotes': None, 'error': str(e)[:80]}
            continue
        if not rows:
            n_skip += 1
            results[key] = {**c, 'serverNotes': None, 'reason': 'no-board'}
            continue
        top = max(rows, key=lambda r: r['score'])
        n_srv = top['score'] - 10000000
        bm = top.get('score_below_max')
        rec = {**c, 'serverNotes': n_srv, 'delta': n_srv - c['notes'],
               'topScore': top['score'], 'topName': top.get('name'), 'topBelowMax': bm}
        results[key] = rec
        if n_srv == c['notes']:
            n_ok += 1
        else:
            n_anom += 1
            log(f"  异常 {c['title'][:26]:26s} {RC[c['rc']]} 库={c['notes']} 服务器={n_srv} "
                  f"差={n_srv - c['notes']:+d} (top {top.get('name')} {top['score']})")
        if i % 200 == 0:
            el = time.time() - t0
            log(f'  [{i}/{len(charts)}] 一致{n_ok} 异常{n_anom} 空榜{n_skip} 失败{n_fail} '
                f'用时{el:.0f}s')
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump({'charts': results}, f, ensure_ascii=False)
        time.sleep(a.pause)

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump({'scannedAt': int(time.time()), 'limit': a.limit, 'charts': results},
                  f, ensure_ascii=False, indent=0)

    total = len(results)
    print()
    print(f'扫描完成：{total} 张谱面')
    print(f'  物量一致      : {n_ok}')
    print(f'  物量异常      : {n_anom}')
    print(f'  无榜单数据    : {n_skip}')
    print(f'  请求失败      : {n_fail}')
    print(f'结果写入 {out_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
