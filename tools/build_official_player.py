"""把官方接口抓到的成绩转成网页用的数据格式，并做校验。

官方的 song_id 是游戏内 id（如 arcanaeden），和 data/songs.json 里的 jacket 字段一致，
所以用它来对 idx / 难度，比按曲名对更可靠。

两套服务器各出各的文件，互不覆盖：
    global → data/players/official.json      + official.csv
    cn     → data/players/official_cn.json   + official_cn.csv

用法：
    python tools/build_official_player.py --server global
    python tools/build_official_player.py --server cn
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# 打包后 __file__ 在临时解包目录：songs.json 在内置资源里，
# 而成绩要写在 exe 旁边。两者必须分开，否则要么读不到曲库、
# 要么写出来的成绩随进程消失（表现为「抓取成功但看不到数据」）。
if getattr(sys, 'frozen', False):
    BUNDLE = getattr(sys, '_MEIPASS', HERE)
    if os.path.basename(BUNDLE) == 'tools':
        BUNDLE = os.path.dirname(BUNDLE)
    WRITE_ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE = ROOT
    WRITE_ROOT = ROOT
RC_NAME = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}

SERVERS = {
    'global': {'raw': 'official_raw.json', 'out': 'official.json', 'csv': 'official.csv',
               'label': '国际服'},
    'cn': {'raw': 'official_cn_raw.json', 'out': 'official_cn.json', 'csv': 'official_cn.csv',
           'label': '国服'},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--server', choices=list(SERVERS), default='global')
    ap.add_argument('--raw', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    srv = SERVERS[a.server]

    def p(name):
        return os.path.join(WRITE_ROOT, 'data', 'players', name)

    os.makedirs(os.path.join(WRITE_ROOT, 'data', 'players'), exist_ok=True)

    raw_path = a.raw or p(srv['raw'])
    if not os.path.isfile(raw_path):
        raise SystemExit(f'找不到 {raw_path}\n先运行：python tools/fetch_official_scores.py '
                         f'--server {a.server}')
    raw = json.load(open(raw_path, encoding='utf-8'))
    recs = raw['records']
    # 曲库是只读的内置资源，从 BUNDLE 读
    songs_path = os.path.join(BUNDLE, 'data', 'songs.json')
    if not os.path.isfile(songs_path):
        songs_path = os.path.join(WRITE_ROOT, 'data', 'songs.json')
    songs = json.load(open(songs_path, encoding='utf-8'))['songs']

    # (jacket, rc) -> (idx, constant, notes, level, title)
    index = {}
    for s in songs:
        for d in s['diff']:
            index[(s.get('jacket'), d['rc'])] = (s['idx'], d['const'], d['notes'], d['level'], s['title'])

    scores, miss = [], []
    seen = set()
    for r in recs:
        key = (r['song_id'], int(r['difficulty']))
        if key in seen:                              # 官方偶尔同一谱面返回多条
            continue
        seen.add(key)
        hit = index.get(key)
        if not hit:
            miss.append(key)
            continue
        idx, const, notes, level, title = hit
        scores.append({
            'idx': idx, 'rc': int(r['difficulty']), 'score': int(r['score']),
            'title': title, 'level': level, 'constant': const, 'notes': notes,
            'pure': r.get('shiny_perfect_count'), 'far': r.get('near_count'),
            'miss': r.get('miss_count'), 'clear': r.get('best_clear_type'),
            'time': r.get('time_played'), 'belowMax': r.get('score_below_max'),
            'isMax': r.get('score_below_max') == 0,
        })

    played = len(scores)
    # MAX 的唯一权威依据是服务器字段 score_below_max == 0。
    # 绝不能拿 "score > 1e7" 判 MAX：那只说明是 PM（全 PURE，可有 FAR 之外的扣分），
    # 实际有 1316 张谱面 score > 1e7 却仍有扣分（belowMax > 0）。
    maxed = sum(1 for s in scores if s['belowMax'] == 0)
    pm_like = sum(1 for s in scores if s['score'] > 10000000)
    # 交叉核对：belowMax 应等于 距 MAX 的扣分 = (perfect-shiny) + near*2
    # 交叉核对。注意：官方的 shiny_perfect_count 不是"小 P 数"，而是该次游玩的 PURE(P) 数；
    # perfect_count 才是 P 总数。二者在多数记录里恰好相等（即 PURE 全是小 P），
    # 但有 72 张谱面 shiny < perfect —— 这类记录里 PURE 数不等于 SHINY 数，
    # 说明服务器返回的是"历史记录"而非"最佳记录"的判定明细，不能用来反推扣分。
    # 因此 MAX 只认 belowMax == 0 这个字段本身，不做公式反推。
    inconsistent = [s for s in scores
                    if s['belowMax'] is not None
                    and s['belowMax'] != (s['notes'] - s['score'] + 10000000)]
    # above: 直接用 分数差 反算的扣分是否与 belowMax 一致（这两者都是服务器给的，只作 sanity check）
    by_rc = {RC_NAME[rc]: sum(1 for s in scores if s['rc'] == rc) for rc in range(5)}
    meta = {
        'source': f"{srv['label']}官方接口",
        'server': a.server,
        'playerName': raw.get('playerName') or '',
        'fetchedAt': raw.get('fetchedAt'),
        'count': played,
        'maxed': maxed,
        'pmLike': pm_like,
        'byDifficulty': by_rc,
        'unmatched': len(miss),
        'belowMaxInconsistent': len(inconsistent),
        # 抓取脚本做的 PTT 校对（官方 PTT vs 用抓到的成绩重算的 PTT）
        'officialPtt': raw.get('officialPtt'),
        'calcPtt': raw.get('calcPtt'),
    }
    out = a.out or p(srv['out'])
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'meta': meta, 'scores': scores}, f, ensure_ascii=False, indent=0)

    csv_path = p(srv['csv'])
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        import csv
        w = csv.writer(f)
        w.writerow(['idx', 'ratingClass', 'score', 'title', 'level', 'constant', 'notes'])
        for s in scores:
            w.writerow([s['idx'], s['rc'], s['score'], s['title'], s['level'], s['constant'], s['notes']])

    print(json.dumps(meta, ensure_ascii=False))
    print(f'MAX（belowMax=0）{maxed} 张 · PM 区(score>1e7 但未 MAX) {pm_like - maxed} 张 · '
          f'belowMax 与分数自洽性：{"全部一致" if not inconsistent else str(len(inconsistent)) + " 条不一致"}')
    if inconsistent:
        for s in inconsistent[:5]:
            print('  ', s['title'], s['score'], s['notes'], 'belowMax=', s['belowMax'])
    if miss:
        print(f'未匹配 {len(miss)} 条（曲库里没有这些 song_id）：', miss[:12])
    # 抽查
    for s in scores[:3]:
        print(' ', s['title'], RC_NAME[s['rc']], s['score'], f"SHINY {s['pure']}/{s['notes']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())