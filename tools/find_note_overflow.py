"""寻找服务器物量异常：从排行榜 Top 数据里找「分数高得超出理论 MAX」的谱面。

关键推理：
    一张谱面的理论最高分 = 1e7 + 物量（每个 NOTE 最多 1 分）。
    如果服务器端的物量 N_srv 大于曲库物量 N_lib，那么服务器允许的最高分就是 1e7 + N_srv。
    反过来，如果有人在某谱面打出 score > 1e7 + N_lib，就**证明**服务器物量比曲库多！

This is the smoking gun:
    score - 1e7 > 曲库物量   →  服务器物量异常 +N
"""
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
    cookie = build_cookie()
    songs = json.load(open(os.path.join(ROOT, 'data', 'songs.json'), encoding='utf-8'))['songs']
    charts = []
    for s in songs:
        for d in s['diff']:
            charts.append({'song_id': s.get('jacket'), 'rc': d['rc'], 'notes': d['notes'],
                           'title': s['title'], 'idx': s['idx']})

    print(f'检查 {len(charts)} 张谱面：是否有人的分数超过「1e7 + 曲库物量」')
    print('（超过即证明服务器物量 > 曲库物量）')
    print()

    found = []
    checked = 0
    for i, c in enumerate(charts):
        try:
            d = get_json(f"{BASE}/webapi/score/song?song_id={c['song_id']}"
                         f"&difficulty={c['rc']}&limit=10", cookie, timeout=12, retries=1)
            rows = d.get('value') or []
        except Exception:
            continue
        if not rows:
            continue
        checked += 1
        top = max(rows, key=lambda r: r['score'])
        over = top['score'] - 10000000 - c['notes']
        if over > 0:
            found.append((over, c, top))
            print(f"  ★ {c['title'][:26]:26s} {RC[c['rc']]} 库物量={c['notes']} "
                  f"最高分={top['score']} 超出={over:+d} (玩家 {top.get('name')})")
        if i % 300 == 0:
            print(f'  [{i}/{len(charts)}] 已查 {checked} 有榜，异常 {len(found)}', flush=True)
        time.sleep(0.05)

    print()
    print(f'完成：查了 {checked} 张有排行榜的谱面，发现「分数超出理论 MAX」{len(found)} 张')
    if found:
        print('\n这些就是服务器物量 > 曲库物量的铁证：')
        for over, c, top in sorted(found, key=lambda x: -x[0]):
            print(f"  {c['title'][:30]:30s} {RC[c['rc']]}  曲库={c['notes']}  "
                  f"服务器>={top['score'] - 10000000}  (+{over})")
    with open(os.path.join(ROOT, 'data', 'players', 'note_overflow.json'), 'w', encoding='utf-8') as f:
        json.dump([{'title': c['title'], 'rc': c['rc'], 'libNotes': c['notes'],
                    'topScore': t['score'], 'over': o, 'player': t.get('name')}
                   for o, c, t in found], f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()