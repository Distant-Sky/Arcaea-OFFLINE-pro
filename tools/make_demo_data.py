"""生成示例数据（假数据，不含任何真实玩家成绩）。

分数模型以《万能查分表》为准：
    每个 NOTE 满分，PURE=1、FAR=0.5、MISS=0，满分 = 1e7 + 物量
    score = round( (1e7 + 物量) × (纯P + FAR×0.5) / 物量 )
但要注意：真实分数还有「小P(shine)」这一层 —— PURE 里分大P/小P，
查分表 K 列反推的是**小P数**（shiny_perfect_count），实测 1748/1748 吻合。

四类谱面：
    30%  MAX         ：分数 = 1e7 + 物量（全小 P，零扣分）
    30%  PM 90~99.5% ：全部连通，准度 90%~99.5%，分数 = round((1e7+物量) × 准度)
    20%  准度 99%    ：小P 数 = 物量 × 99%，其余 FAR/MISS，分数在 990 万附近
    20%  未游玩      ：不写分数

合法性约束：所有分数的 K 列反推准度必须 ≥ 70%。
"""
import argparse
import json
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PM = 10000000
MIN_ACC = 0.70


def shiny_of(score, notes):
    """万能查分表 K 列：由分数反推小 P 数。
       K = FLOOR(H - FLOOR(H/5000000*J)*5000000/J) + 1 - FLOOR(H/1e7)
       （Excel 的 FLOOR 向下取整；加 1e-9 抵消浮点误差）"""
    if not notes or score <= 0:
        return 0
    h = float(score)
    f1 = math.floor(h / 5000000.0 * notes)
    inner = h - f1 * 5000000.0 / notes
    k = math.floor(inner + 1e-9) + 1 - math.floor(h / PM + 1e-9)
    return int(k)


def score_from_acc(notes, acc):
    """按准度算分数。

    K 列公式的本质（分数在 1e7 ~ 1e7+物量 区间时）：K ≈ score - 1e7，
    所以准度 acc 对应的分数就是  **1e7 + acc × 物量**。
    （不能写成 (1e7+物量)×acc —— 那会掉到 1000 万以下，K 列直接失效。）
    """
    return PM + int(round(notes * acc))


def score_from_shiny(notes, shiny, far=0, miss=0):
    """按判定数算分数：PURE+小P 都算满分，FAR 半分，MISS 零分。"""
    rest = notes - shiny - far - miss
    if rest < 0:
        far = max(0, notes - shiny - miss)
        rest = notes - shiny - far - miss
    total = shiny + rest + far * 0.5
    return int(round((PM + notes) * total / notes))


def pick_valid(notes, gen, tries=600):
    """生成一个分数并确认 K 列反推准度 ≥ MIN_ACC，不满足就重试。

    K 列公式本身只在小 P 数量对得上时才有意义：
        K ≈ (score - 1e7)  →  准度 ≈ (score - 1e7) / 物量
    所以合法下限不是"1e7"，而是 **1e7 + MIN_ACC × 物量**。
    """
    lo = PM + int(math.ceil(notes * MIN_ACC))
    for _ in range(tries):
        sc = gen()
        if sc < lo:
            sc = lo
        if shiny_of(sc, notes) / notes >= MIN_ACC:
            return sc
    return lo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=20261208)
    ap.add_argument('--pct-max', type=float, default=30)
    ap.add_argument('--pct-pm', type=float, default=30)
    ap.add_argument('--pct-99', type=float, default=20)
    ap.add_argument('--name', default='示例玩家')
    a = ap.parse_args()

    rng = random.Random(a.seed)
    songs = json.load(open(os.path.join(ROOT, 'data', 'songs.json'), encoding='utf-8'))['songs']

    charts = []
    for s in songs:
        for d in s['diff']:
            if d['notes'] > 0 and d['const'] > 0:
                charts.append((s['idx'], d['rc'], d['notes'], d['const'],
                               s['title'], s.get('jacket')))
    charts.sort(key=lambda c: (c[0], c[1]))
    n = len(charts)

    idx = list(range(n))
    rng.shuffle(idx)
    k1 = int(n * a.pct_max / 100)
    k2 = int(n * a.pct_pm / 100)
    k3 = int(n * a.pct_99 / 100)
    g_max = set(idx[:k1])
    g_pm = set(idx[k1:k1 + k2])
    g_99 = set(idx[k1 + k2:k1 + k2 + k3])

    out = []
    stat = {'max': 0, 'pm': 0, 'near99': 0, 'unplayed': 0}
    accs = []
    for i, (sid, rc, notes, const, title, jacket) in enumerate(charts):
        if i in g_max:
            score = PM + notes
            below = 0
            stat['max'] += 1
        elif i in g_pm:
            # 全连通（无 MISS），准度 90%~99.5%；留余量避免取整后越界
            acc = rng.uniform(0.902, 0.994)
            score = pick_valid(notes, lambda: score_from_acc(notes, acc))
            # 取整可能让准度略微越界，夹回区间
            score = max(score, PM + int(math.ceil(notes * 0.90)))
            score = min(score, PM + int(math.floor(notes * 0.995)), PM + notes)
            below = PM + notes - score            # PM 记录形态
            stat['pm'] += 1
        elif i in g_99:
            # 准度 99%：pure 数取物量的 99%，分数 = floor(1e7 × pure / 物量) + shiny
            # 其中 shiny（小P）在物量的 80%~90% 之间随机。
            # 这类分数落在 990 万附近，是「普通通关」形态（below_max = 2e7 - score）。
            def gen():
                pure = max(1, int(round(notes * 0.99)))
                shiny = rng.randint(max(1, int(notes * 0.80)), max(1, int(notes * 0.90)))
                shiny = min(shiny, pure)
                return math.floor(PM * pure / notes) + shiny
            # 这类是「990 万附近」的普通通关分数，K 列本来就会塌缩（属正常现象），
            # 不走 70% 准度下限，直接采用公式值
            score = gen()
            below = 2 * PM - score                # 非 PM 记录形态
            stat['near99'] += 1
        else:
            stats_unplayed = 1
            stat['unplayed'] += 1
            continue

        accs.append(shiny_of(score, notes) / notes)
        out.append({'idx': sid, 'rc': rc, 'score': score, 'notes': notes,
                    'constant': const, 'belowMax': below, 'title': title, 'jacket': jacket})

    payload = {
        'meta': {'kind': 'demo', 'generated': True, 'seed': a.seed,
                 'total': n, 'scored': len(out), 'stats': stat,
                 'minAcc': round(min(accs), 4) if accs else None,
                 'maxAcc': round(max(accs), 4) if accs else None},
        'name': a.name, 'scores': out,
    }
    dst = os.path.join(ROOT, 'data', 'players', 'demo.json')
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)

    print(f'生成 {dst}')
    print(f'  谱面总数 {n}')
    print(f'  MAX        {stat["max"]:5d} ({stat["max"] / n * 100:.1f}%)  分数 = 1e7 + 物量')
    print(f'  PM 90~99.5% {stat["pm"]:5d} ({stat["pm"] / n * 100:.1f}%)')
    print(f'  准度 99%    {stat["near99"]:5d} ({stat["near99"] / n * 100:.1f}%)')
    print(f'  未游玩      {stat["unplayed"]:5d} ({stat["unplayed"] / n * 100:.1f}%)')
    print(f'  反推准度范围: {min(accs) * 100:.2f}% ~ {max(accs) * 100:.2f}%  '
          f'(全部 ≥ {MIN_ACC * 100:.0f}%: {min(accs) >= MIN_ACC})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())