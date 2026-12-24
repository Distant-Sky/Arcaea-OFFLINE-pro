"""生成示例数据（假数据，不含任何真实玩家成绩）。

计分模型（已用 data/players/official.json 的 1767 条真实记录逐条核对，全部吻合）：
    满分 = 1e7 + 物量
    score = FLOOR(1e7 × (PURE + FAR/2) / 物量) + 大P数
其中「大P数」= 查分表 K 列（shiny_perfect_count），FLOOR 为向下取整；
PURE 里包含大P；大P 每个额外 +1 分。所有 NOTE 都是大P时 score = 1e7 + 物量。

四类谱面（默认占比，数量按最大余数法精确分配）：
    5%  MAX      ：分数 = 1e7 + 物量，belowMax = 0
    35% PM       ：全 PURE，准度（K列/物量）99%~99.9%，分数 > 1e7 且 < MAX
    40% 常规     ：分数占满分 96%~99.9%，准度（K列/物量）80%~99%，分数 < 1e7
    20% 未游玩   ：不写分数

「合法」约束：
    · 每条分数都由合法的判定数（PURE / FAR / MISS / 大P数）按上面的公式算出，
      不是直接拼一个任意数字；生成后还会反算校验。
    · belowMax 按官方数据口径：MAX=0；PM=满分-分数；常规=2e7-分数。
    · 常规类分数同时满足「占满分 96%~99.9%」和「占 1e7 的 96%~99.9%」两个口径；
      准度按查分表 K 列公式反算后落在要求区间内。
    · PM 类需要至少有一个整数大P数能满足 99%~99.9% 的 K 列准度；物量过小的谱面
      （当前曲库只有物量 44 的一张）做不到，会排除在 PM 组之外，由其他三类容纳。
      如果命令行请求的 PM 数量超过可满足的谱面数，会直接报错，绝不生成越界分数。
"""
import argparse
import json
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PM = 10000000

# 区间都用「千分比」整数表示，避免浮点边界误差：80000 = 80%，99900 = 99.9%
REGULAR_SCORE_LO = 96000
REGULAR_SCORE_HI = 99900
REGULAR_ACC_LO = 80000
REGULAR_ACC_HI = 99000
PM_ACC_LO = 99000
PM_ACC_HI = 99900


def shiny_of(score, notes):
    """查分表 K 列：由分数反推大P数。
       K = FLOOR(H - FLOOR(H/5000000*J)*5000000/J) + 1 - FLOOR(H/1e7)
       （Excel 的 FLOOR 向下取整；加 1e-9 抵消浮点误差）"""
    if not notes or score <= 0:
        return 0
    h = float(score)
    f1 = math.floor(h / 5000000.0 * notes)
    inner = h - f1 * 5000000.0 / notes
    k = math.floor(inner + 1e-9) + 1 - math.floor(h / PM + 1e-9)
    return int(k)


def score_from_judgements(notes, pure, far, miss, shiny):
    """按合法判定数算分数。

    pure/far/miss 是全部 NOTE 的判定统计（pure 包含大P），shiny 是其中的大P数。
    PURE 拿满基础分，FAR 拿一半，MISS 为 0；大P 再各 +1 分。
    """
    if pure < 0 or far < 0 or miss < 0 or pure + far + miss != notes:
        raise ValueError(f'非法判定数: notes={notes}, pure={pure}, far={far}, miss={miss}')
    if not (0 <= shiny <= pure):
        raise ValueError(f'大P数不在 PURE 范围内: pure={pure}, shiny={shiny}')
    base = (PM * (2 * pure + far)) // (2 * notes)     # floor(PM * (pure + far/2) / notes)
    return base + shiny


def _ceil_ratio(n, num, den):
    return -((-n * num) // den)


def _floor_ratio(n, num, den):
    return (n * num) // den


def score_bounds(notes):
    """常规类分数的允许区间（整数、包含端点）。

    以满分(1e7+物量)为分母的 96%~99.9%，同时收紧到以 1e7 为分母的 96%~99.9%，
    这样两种「分数百分比」口径都不会越界。
    """
    maxs = PM + notes
    lo = max(_ceil_ratio(maxs, REGULAR_SCORE_LO, 100000),
             _ceil_ratio(PM, REGULAR_SCORE_LO, 100000))
    hi = min(_floor_ratio(maxs, REGULAR_SCORE_HI, 100000),
             _floor_ratio(PM, REGULAR_SCORE_HI, 100000))
    return lo, hi


def acc_bounds(notes, lo_bp, hi_bp):
    """K列准度（大P数/物量）对应的整数大P数区间（包含端点）。"""
    return (_ceil_ratio(notes, lo_bp, 100000),
            _floor_ratio(notes, hi_bp, 100000))


def pm_k_range(notes):
    """PM 类合法的整数大P数区间；没有整数解时返回 None（不能合法生成）。"""
    lo, hi = acc_bounds(notes, PM_ACC_LO, PM_ACC_HI)
    hi = min(hi, notes - 1)          # 大P 全满就是 MAX，归入 MAX 类
    return (lo, hi) if lo <= hi else None


def make_regular_score(rng, notes, tries=5000):
    """生成一条常规类成绩（<1e7），返回 (score, 判定数证明)。"""
    lo_h, hi_h = score_bounds(notes)
    lo_k, hi_k = acc_bounds(notes, REGULAR_ACC_LO, REGULAR_ACC_HI)
    for _ in range(tries):
        # 先抽总 PURE 比例，再在允许的大P区间里抽 shiny；其余全是 MISS。
        pure = int(round(notes * rng.uniform(0.9605, 0.9988)))
        pure = max(1, min(notes, pure))
        k_hi = min(pure, hi_k)
        if lo_k > k_hi:
            continue
        shiny = rng.randint(lo_k, k_hi)
        score = score_from_judgements(notes, pure, 0, notes - pure, shiny)
        if not (lo_h <= score <= hi_h):
            continue
        k = shiny_of(score, notes)
        if lo_k <= k <= hi_k:
            return score, {'pure': pure, 'far': 0, 'miss': notes - pure,
                           'shiny': shiny, 'k': k}
    raise RuntimeError(f'无法为物量 {notes} 的谱面生成符合区间的合法常规分数')


def make_pm_score(rng, notes):
    """生成一条 PM（未 MAX）成绩，返回 (score, 判定数证明)。"""
    rng_k = pm_k_range(notes)
    if rng_k is None:
        raise ValueError(f'物量 {notes} 的谱面没有合法 PM 大P数区间')
    lo_k, hi_k = rng_k
    shiny = rng.randint(lo_k, hi_k)
    score = PM + shiny
    k = shiny_of(score, notes)
    if k != shiny:
        raise AssertionError(f'PM 分数反推大P数不一致: notes={notes}, score={score}, '
                             f'k={k}, shiny={shiny}')
    return score, {'pure': notes, 'far': 0, 'miss': 0, 'shiny': shiny, 'k': k}


def apportion(n, pcts):
    """按最大余数法把 n 个位置分给四类，保证合计正好为 n。"""
    raw = [n * p / 100.0 for p in pcts]
    counts = [int(math.floor(x)) for x in raw]
    rem = n - sum(counts)
    order = sorted(range(len(pcts)), key=lambda i: raw[i] - counts[i], reverse=True)
    for i in order[:rem]:
        counts[i] += 1
    return counts


def validate_rows(rows, proofs):
    """逐条校验生成结果；任何一项不满足都抛错。"""
    for row in rows:
        sid, rc = row['idx'], row['rc']
        notes, score, below = row['notes'], row['score'], row['belowMax']
        proof = proofs[(sid, rc)]
        max_score = PM + notes

        # 1) 分数可以由合法判定数算出，且 K 列反推大P数一致
        calc = score_from_judgements(notes, proof['pure'], proof['far'],
                                     proof['miss'], proof['shiny'])
        if calc != score:
            raise AssertionError(f'分数与判定数不一致: {row["title"]} {sid}/{rc}')
        k = shiny_of(score, notes)
        if k != proof['k']:
            raise AssertionError(f'大P数反推不一致: {row["title"]} {sid}/{rc}')
        if not (0 <= score <= max_score):
            raise AssertionError(f'分数越界: {row["title"]} {sid}/{rc} score={score}')

        if score == max_score:
            # MAX
            if below != 0 or k != notes:
                raise AssertionError(f'MAX 记录字段不一致: {row["title"]} {sid}/{rc}')
        elif score > PM:
            # PM（全 PURE，未 MAX）
            if below != max_score - score:
                raise AssertionError(f'PM belowMax 不一致: {row["title"]} {sid}/{rc}')
            if not (proof['pure'] == notes and proof['far'] == 0 and proof['miss'] == 0):
                raise AssertionError(f'PM 判定数不是全 PURE: {row["title"]} {sid}/{rc}')
            lo_k, hi_k = acc_bounds(notes, PM_ACC_LO, PM_ACC_HI)
            if not (lo_k <= k <= hi_k):
                raise AssertionError(f'PM 准度越界: {row["title"]} {sid}/{rc} k={k}/{notes}')
        else:
            # 常规（<1e7）
            if below != 2 * PM - score:
                raise AssertionError(f'常规 belowMax 不一致: {row["title"]} {sid}/{rc}')
            lo_h, hi_h = score_bounds(notes)
            if not (lo_h <= score <= hi_h):
                raise AssertionError(f'常规分数越界: {row["title"]} {sid}/{rc} '
                                     f'score={score} bounds=({lo_h},{hi_h})')
            lo_k, hi_k = acc_bounds(notes, REGULAR_ACC_LO, REGULAR_ACC_HI)
            if not (lo_k <= k <= hi_k):
                raise AssertionError(f'常规准度越界: {row["title"]} {sid}/{rc} k={k}/{notes}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=20261208)
    ap.add_argument('--pct-max', type=float, default=5)
    ap.add_argument('--pct-pm', type=float, default=35)
    ap.add_argument('--pct-regular', '--pct-99', dest='pct_regular', type=float, default=40,
                    help='常规谱面占比（默认 40；--pct-99 为旧参数别名）')
    ap.add_argument('--name', default='示例玩家')
    a = ap.parse_args()

    used_pct = a.pct_max + a.pct_pm + a.pct_regular
    if min(a.pct_max, a.pct_pm, a.pct_regular) < 0 or used_pct > 100:
        ap.error('占比不能为负，且 MAX + PM + 常规不能超过 100')
    pct_unplayed = 100 - used_pct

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

    k_max, k_pm, k_reg, k_unplayed = apportion(
        n, [a.pct_max, a.pct_pm, a.pct_regular, pct_unplayed])

    all_idx = list(range(n))
    rng.shuffle(all_idx)
    pm_eligible = [i for i in all_idx if pm_k_range(charts[i][2]) is not None]
    if k_pm > len(pm_eligible):
        raise SystemExit(
            f'PM 需要 {k_pm} 张，但只有 {len(pm_eligible)} 张谱面存在合法的 '
            f'99%~99.9% 准度整数解（物量过小的谱面无法满足）；请降低 --pct-pm。')
    g_pm = set(rng.sample(pm_eligible, k_pm))
    rest = [i for i in all_idx if i not in g_pm]
    rng.shuffle(rest)
    g_max = set(rest[:k_max])
    g_reg = set(rest[k_max:k_max + k_reg])

    out = []
    proofs = {}
    stat = {'max': 0, 'pm': 0, 'regular': 0, 'unplayed': 0}
    acc_by_cat = {'max': [], 'pm': [], 'regular': []}
    score_pct_by_cat = {'max': [], 'pm': [], 'regular': []}
    for i, (sid, rc, notes, const, title, jacket) in enumerate(charts):
        if i in g_max:
            score = PM + notes
            below = 0
            proof = {'pure': notes, 'far': 0, 'miss': 0, 'shiny': notes, 'k': notes}
            cat = 'max'
        elif i in g_pm:
            score, proof = make_pm_score(rng, notes)
            below = PM + notes - score
            cat = 'pm'
        elif i in g_reg:
            score, proof = make_regular_score(rng, notes)
            below = 2 * PM - score
            cat = 'regular'
        else:
            stat['unplayed'] += 1
            continue

        stat[cat] += 1
        acc_by_cat[cat].append(proof['k'] / notes)
        score_pct_by_cat[cat].append(score / (PM + notes))
        proofs[(sid, rc)] = proof
        out.append({'idx': sid, 'rc': rc, 'score': score, 'notes': notes,
                    'constant': const, 'belowMax': below, 'title': title, 'jacket': jacket})

    if stat['unplayed'] != k_unplayed or len(out) != k_max + k_pm + k_reg:
        raise AssertionError('分类数量分配不一致')
    validate_rows(out, proofs)

    scored_accs = [acc_by_cat[c][j] for c in ('max', 'pm', 'regular')
                   for j in range(len(acc_by_cat[c]))]
    payload = {
        'meta': {'kind': 'demo', 'generated': True, 'seed': a.seed,
                 'total': n, 'scored': len(out), 'stats': stat,
                 'minAcc': round(min(scored_accs), 4) if scored_accs else None,
                 'maxAcc': round(max(scored_accs), 4) if scored_accs else None},
        'name': a.name, 'scores': out,
    }
    dst = os.path.join(ROOT, 'data', 'players', 'demo.json')
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)

    def pct_range(cat, vals):
        return f'{min(vals) * 100:.2f}% ~ {max(vals) * 100:.2f}%' if vals else '—'

    print(f'生成 {dst}')
    print(f'  谱面总数 {n}')
    print(f'  MAX        {stat["max"]:5d} ({stat["max"] / n * 100:.1f}%)  分数 = 1e7 + 物量')
    print(f'  PM         {stat["pm"]:5d} ({stat["pm"] / n * 100:.1f}%)  准度 {pct_range("pm", acc_by_cat["pm"])}')
    print(f'  常规       {stat["regular"]:5d} ({stat["regular"] / n * 100:.1f}%)  '
          f'分数占满分 {pct_range("regular", score_pct_by_cat["regular"])}  '
          f'准度 {pct_range("regular", acc_by_cat["regular"])}')
    print(f'  未游玩     {stat["unplayed"]:5d} ({stat["unplayed"] / n * 100:.1f}%)')
    print(f'  合法性校验通过：{len(out)} 条成绩的分数/判定数/K列/belowMax 全部自洽')
    print(f'  准度范围: {min(scored_accs) * 100:.2f}% ~ {max(scored_accs) * 100:.2f}%')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
