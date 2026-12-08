"""用本账号已有的 MAX 记录（belowMax == 0）反读服务器物量，无需请求排行榜。

MAX 记录：所有判定都是小 P，零扣分，所以  score = 1e7 + N_server  →  N_server = score - 1e7。
与曲库物量比对即可发现异常。这部分能覆盖的谱面直接定性，剩下的才需要去查排行榜。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

RC = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}

off = json.load(open(os.path.join(ROOT, 'data', 'players', 'official.json'), encoding='utf-8'))['scores']
out_path = os.path.join(ROOT, 'data', 'players', 'server_notes.json')

maxed = [s for s in off if s['belowMax'] == 0]
print(f'本账号 MAX 记录（belowMax=0）: {len(maxed)} 张，可直接反读物量')

anom, ok = [], []
for s in maxed:
    n_srv = s['score'] - 10000000
    delta = n_srv - s['notes']
    rec = {'song_id': None, 'rc': s['rc'], 'notes': s['notes'], 'title': s['title'],
           'level': s.get('level'), 'constant': s.get('constant'), 'idx': s['idx'],
           'serverNotes': n_srv, 'delta': delta, 'source': 'own-max'}
    (anom if delta else ok).append(rec)

print(f'  一致: {len(ok)}   异常: {len(anom)}')
for r in anom:
    print(f"  {r['title'][:28]:28s} {RC[r['rc']]} 库={r['notes']} 服务器={r['serverNotes']} "
          f"差={r['delta']:+d}")

# 合并进已有结果
existing = {}
if os.path.isfile(out_path):
    existing = json.load(open(out_path, encoding='utf-8')).get('charts', {}) or {}
for r in ok + anom:
    key = f"{r['idx']}|{r['rc']}"
    existing.setdefault(key, r)

with open(out_path, 'w', encoding='utf-8') as f:
    json.dump({'charts': existing}, f, ensure_ascii=False, indent=0)
print(f'\n已记录 {len(existing)} 条到 {out_path}')

# 输出「已被证伪异常」的谱面集合，供扫描脚本跳过
verdict_path = os.path.join(ROOT, 'data', 'players', 'note_verdicts.json')
json.dump({'verifiedOk': [f"{r['idx']}|{r['rc']}" for r in ok],
           'anomaly': [f"{r['idx']}|{r['rc']}" for r in anom]},
          open(verdict_path, 'w', encoding='utf-8'), ensure_ascii=False)
print(f'已验证无异常 {len(ok)} 张 → {verdict_path}')