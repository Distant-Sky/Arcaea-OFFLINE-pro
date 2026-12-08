"""交叉校验：官方账号成绩 vs 桌面查分表（7.3.1）里的成绩。
两者都是同一个账号，分数应当基本一致；差异能直接暴露查分表里的过期/漏填条目。"""
import json
import os
import sys

import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESKTOP = os.path.join(os.path.expanduser('~'), 'Desktop')
RC_NAME = {0: 'PST', 1: 'PRS', 2: 'FTR', 3: 'BYD', 4: 'ETR'}


def main():
    table_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(DESKTOP, 'Arcaea 万能查分表7.3.1.xls')
    off = json.load(open(os.path.join(ROOT, 'data', 'players', 'official.json'), encoding='utf-8'))['scores']
    songs = json.load(open(os.path.join(ROOT, 'data', 'songs.json'), encoding='utf-8'))['songs']
    # idx|rc -> 官方
    official = {(s['idx'], s['rc']): s for s in off}

    # 表里 曲名+难度 -> 分数（表的 idx 与游戏 idx 一致时直接用）
    sh = xlrd.open_workbook(table_path).sheet_by_index(0)
    table = {}
    for r in range(1, sh.nrows):
        try:
            idx = int(sh.cell_value(r, 0)); rc = int(sh.cell_value(r, 5))
        except Exception:
            continue
        h = sh.cell_value(r, 7)
        if isinstance(h, str) and not h.strip():
            h = 0
        try:
            h = int(float(h))
        except Exception:
            h = 0
        table[(idx, rc)] = h

    same = diff = only_table = only_off = 0
    diffs = []
    for k, sc in table.items():
        o = official.get(k)
        if not o:
            if sc or 0:
                only_table += 1
            continue
        th = -1 if sc == -1 else sc
        oh = o['score']
        # 表里 -1 = MAX（1e7+物量），官方是真实分数
        if sc == -1:
            expect = 10000000 + o['notes']
            if abs(oh - expect) <= 0:
                same += 1
            else:
                diff += 1
                diffs.append((k, RC_NAME[k[1]], o['title'], 'MAX', oh))
        elif sc == 0:
            only_table += 1
        elif th == oh:
            same += 1
        else:
            diff += 1
            diffs.append((k, RC_NAME[k[1]], o['title'], sc, oh))
    for k in official:
        if k not in table:
            only_off += 1

    print(f'官方成绩 {len(official)} 条；查分表 {len([1 for v in table.values() if v])} 条有分数')
    print(f'  分数一致 {same} · 不一致 {diff} · 仅在表里 {only_table} · 仅在官方 {only_off}')
    if diffs:
        print('  前 10 处差异（表 → 官方）：')
        for d in diffs[:10]:
            print('   ', d)
    return 0


if __name__ == '__main__':
    sys.exit(main())