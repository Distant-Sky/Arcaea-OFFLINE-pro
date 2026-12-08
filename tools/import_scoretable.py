#!/usr/bin/env python3
"""把桌面上的《Arcaea 万能查分表6.13.2.xls》里的成绩抽出来，
按 7.3.1 曲目表更新（新增谱面自动补行、idx/曲包/版本/定数/物量同步），输出到 web/data/。

用法：
    python tools/import_scoretable.py            # 默认读桌面 6.13.2
    python tools/import_scoretable.py <xls路径>

输出：
    web/data/players/6.13.2.json   —— 网页「示例数据」用的成绩包
    web/data/players/6.13.2.csv    —— 同样内容的 csv，方便核对
"""
import csv
import json
import os
import sys
from collections import Counter

import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC_XLS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.expanduser('~'), 'Desktop', 'Arcaea 万能查分表6.13.2.xls')
SONGS = os.path.join(ROOT, 'data', 'songs.json')
OUT_DIR = os.path.join(ROOT, 'data', 'players')
TAG = os.path.splitext(os.path.basename(SRC_XLS))[0].replace('Arcaea 万能查分表', '').strip() or 'custom'


def load_songs():
    data = json.load(open(SONGS, encoding='utf-8'))
    songs = {}
    for s in data['songs']:
        songs[s['idx']] = s
    return songs


def read_xls(path):
    """按固定列序读：A idx / B 曲目 / C 曲包 / D 等级 / E 版本 / F 难度 / G 定数 / H 分数"""
    wb = xlrd.open_workbook(path)
    sh = wb.sheet_by_index(0)
    header = [str(sh.cell_value(0, c)).strip() for c in range(sh.ncols)]
    if header[:8] != ['idx', '曲目', '曲包', '等级', '版本', '难度', '定数', '分数']:
        # 表头不完全一致的旧版：退回按名字找列
        col = {name: i for i, name in enumerate(header)}
        idx_c, lv_c, diff_c = col['idx'], col['等级'], col['难度']
    else:
        idx_c, lv_c, diff_c = 0, 3, 5
    rows = []
    for r in range(1, sh.nrows):
        def cell(c):
            if c >= sh.ncols:
                return ''
            v = sh.cell_value(r, c)
            if isinstance(v, str):
                v = v.strip()
                if v == '' or v.upper() == 'NULL':
                    return ''
            return v

        title = str(cell(1))
        if not title:
            continue
        try:
            idx = int(float(cell(idx_c)))
        except (TypeError, ValueError):
            idx = None
        try:
            diff = int(float(cell(diff_c)))
        except (TypeError, ValueError):
            diff = None
        lv = cell(lv_c)
        try:
            lv = int(float(lv)) if lv != '' else None
        except (TypeError, ValueError):
            lv = None
        const = cell(6)
        score = cell(7)
        try:
            const = float(const) if const != '' else None
        except (TypeError, ValueError):
            const = None
        try:
            score = int(round(float(score))) if score != '' else None
        except (TypeError, ValueError):
            score = None
        rows.append({
            'idx': idx, 'title': title, 'pack': str(cell(2)),
            'level': lv, 'version': str(cell(4)),
            'diff': diff, 'const': const, 'score': score,
        })
    return rows


def build(rows, songs):
    """把查分表行映射到 7.3.1 谱面，返回 (records, stats)"""
    # 先建立 7.3.1 的谱面索引
    chart_by_key = {}
    by_title = {}
    for idx, s in songs.items():
        for d in s['diff']:
            if not (d['const'] > 0):
                continue
            chart_by_key[(idx, d['rc'])] = (s, d)
            by_title.setdefault(s['title'], []).append((idx, d['rc']))

    records = {}
    stats = Counter()
    missing = []
    for row in rows:
        if row['diff'] is None:
            continue
        score = row['score']
        if score is None:
            continue
        if score == -1:
            score = 10000000
        if score <= 0:
            continue
        key = (row['idx'], row['diff'])
        hit = chart_by_key.get(key)
        if not hit:
            # idx 变了：按曲名 + 定数找
            cands = by_title.get(row['title'], [])
            picked = None
            for k in cands:
                s, d = chart_by_key[k]
                if row['const'] is not None and abs(d['const'] - row['const']) < 0.001:
                    picked = k
                    break
            if picked is None and cands:
                picked = cands[0]
            hit = chart_by_key.get(picked) if picked else None
            if hit:
                stats['remapped'] += 1
        if not hit:
            missing.append(row)
            stats['unmatched'] += 1
            continue
        s, d = hit
        k = f"{s['idx']}|{d['rc']}"
        if k in records:
            stats['dup'] += 1
            continue
        records[k] = {
            'idx': s['idx'], 'rc': d['rc'], 'score': score,
            'title': s['title'], 'pack': s['pack'], 'const': d['const'], 'notes': d['notes'],
        }
        stats['matched'] += 1
    out = sorted(records.values(), key=lambda r: (r['idx'], r['rc']))
    return out, stats, missing


def main():
    if not os.path.isfile(SRC_XLS):
        print(f'找不到：{SRC_XLS}')
        return 2
    songs = load_songs()
    rows = read_xls(SRC_XLS)
    records, stats, missing = build(rows, songs)
    os.makedirs(OUT_DIR, exist_ok=True)

    payload = {
        'meta': {
            'source': os.path.basename(SRC_XLS),
            'gameVersion': '7.3.1',
            'importedAt': '2026-12-08',
            'count': len(records),
            'stats': dict(stats),
        },
        'scores': [{'idx': r['idx'], 'rc': r['rc'], 'score': r['score']} for r in records],
    }
    jp = os.path.join(OUT_DIR, f'{TAG}.json')
    with open(jp, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))

    cp = os.path.join(OUT_DIR, f'{TAG}.csv')
    with open(cp, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['idx', 'ratingClass', 'score', 'title', 'pack', 'constant', 'notes'])
        for r in records:
            w.writerow([r['idx'], r['rc'], r['score'], r['title'], r['pack'], r['const'], r['notes']])

    print(f'成绩 {len(records)} 条 -> {jp}')
    print(f'映射统计：{dict(stats)}')
    if missing:
        print('未匹配（曲名/定数已变化或已下架）：')
        for m in missing[:20]:
            print('   ', m['idx'], m['diff'], m['title'], m['const'], m['version'])
    return 0


if __name__ == '__main__':
    sys.exit(main())