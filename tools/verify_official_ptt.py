"""用官方账号成绩重算 Best 50 / PTT，并与桌面查分表里的 U 列公式结果对比。
校验口径与网页一致：MAX = 1e7 + 物量，B50 = (Σ前50 + Σ前10) / 60。"""
import json
import os
import sys

import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def ptt_of(constant, score, notes):
    max_score = 10000000 + notes
    if score >= max_score:
        return constant + 2.2
    if score < 5900000:
        return 0.0
    base = max(min(constant + (score - 9600000) / 200000, constant + 2),
               constant + (score - 9500000) / 300000, 0.0)
    return base + 0.2


def b50(scores):
    vals = sorted((s['ptt'] for s in scores if s['ptt'] > 0), reverse=True)[:50]
    return (sum(vals) + sum(vals[:10])) / 60, vals


def main():
    off = json.load(open(os.path.join(ROOT, 'data', 'players', 'official.json'), encoding='utf-8'))['scores']
    for s in off:
        s['ptt'] = ptt_of(s['constant'], s['score'], s['notes'])
    ptt_off, top = b50(off)

    table_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.expanduser('~'), 'Desktop',
                                                                   'Arcaea 万能查分表7.3.1.xls')
    sh = xlrd.open_workbook(table_path).sheet_by_index(0)
    rows = []
    for r in range(1, sh.nrows):
        g = sh.cell_value(r, 6); h = sh.cell_value(r, 7); j = sh.cell_value(r, 9)
        if not isinstance(g, (int, float)) or g <= 0 or not isinstance(j, (int, float)) or j <= 0:
            continue
        if isinstance(h, str) and not h.strip():
            continue
        h = int(float(h)) if not isinstance(h, str) else 0
        if h == 0:
            continue
        score = (10000000 + j) if h == -1 else h
        rows.append({'title': sh.cell_value(r, 1), 'rc': int(sh.cell_value(r, 5)),
                     'constant': float(g), 'notes': int(j), 'ptt': ptt_of(float(g), score, int(j))})
    ptt_tab, top_tab = b50(rows)

    print(f'官方账号：{len(off)} 条成绩 → PTT {ptt_off:.2f}（前 50 名里最低 {top[-1]:.2f}）')
    print(f'查分表　：{len(rows)} 条成绩 → PTT {ptt_tab:.2f}')
    print(f'差值：{ptt_off - ptt_tab:+.2f}')

    # 找表里对应的 U 列值
    for r in range(1, 4):
        for c in range(0, 25):
            v = sh.cell_value(r, c)
            if isinstance(v, (int, float)) and 10 < v < 14.5:
                print(f'  表格 R{r+1}C{c+1} = {v:.2f}')
                break
        else:
            continue
        break

    # 官方 Top 10
    print('\n官方 Top 10：')
    by_chart = sorted(off, key=lambda s: -s['ptt'])[:10]
    for i, s in enumerate(by_chart, 1):
        print(f"  {i:2d}. {s['title'][:34]:34s} {s['score']:>9d} ptt {s['ptt']:.2f}")
    return 0


if __name__ == '__main__':
    sys.exit(main())