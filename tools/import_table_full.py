#!/usr/bin/env python3
"""用最新版查分表（Arcaea 万能查分表7.3.1.xls）重建网页数据。

和 tools/export_songs.py 的区别：这份是**从查分表本身**导出，
所以等级列、定数、物量、曲名、曲包都和表格 100% 一致（表格是唯一真相）。

产出：
    data/songs.json            谱面表（idx / 曲名 / 曲包 / 等级 / 版本 / 难度 / 定数 / 物量 / 分数）
                               分数是表格里的原始值：-1 = 理论值（PM），其它为实际分数
    data/players/7.3.1.json    同一份成绩，网页「示例数据」用（只含 idx/rc/score）
    data/players/7.3.1.csv     同一份成绩的 csv

用法：
    python tools/import_table_full.py [查分表.xls]
"""
import csv
import json
import os
import sys

import xlrd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESKTOP = os.path.join(os.path.expanduser('~'), 'Desktop')
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(DESKTOP, 'Arcaea 万能查分表7.3.1.xls')
GAME_VERSION = '7.3.1'
RATING_NAME = {0: 'PAST', 1: 'PRESENT', 2: 'FUTURE', 3: 'BEYOND', 4: 'ETERNAL'}
JACKET_DIR = os.path.join(ROOT, 'assets', 'jackets_sm')


def slug(text):
    """曲名 -> 封面文件名（游戏素材是 slug 命名，如 abstraktorderis / abstrusedilemma）"""
    keep = [c for c in text.lower() if c.isalnum()]
    return ''.join(keep)


def jacket_stem(title, stems, game_id=None):
    """封面文件名主干：优先用游戏内的 song id（songlist.json 里的 id），
    没有 songlist 时退回按标题猜。"""
    if not stems:
        return None
    if game_id and game_id in stems:
        return game_id
    for cand in (slug(title), slug(title.split('(')[0]), slug(title.split(' - ')[0]),
                 slug(title.split('feat')[0]), slug(title.split('&')[0])):
        if cand in stems:
            return cand
    return None


def load_game_ids(idx_set):
    """从 songlist.json 取 idx -> 游戏内 song id（封面文件就是用这个命名）"""
    # songlist.json 在迁移后位于 tools/素材与脚本/
    mat_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           '素材与脚本')
    for cand in (os.path.dirname(SRC), SRC, mat_dir,
                 os.path.join(os.path.expanduser('~'), 'Desktop')):
        p = cand if cand.lower().endswith('.json') else os.path.join(cand, 'songlist.json')
        if not os.path.isfile(p):
            continue
        try:
            data = json.load(open(p, encoding='utf-8'))
        except Exception:
            continue
        out = {}
        for s in data.get('songs', []):
            if s.get('idx') in idx_set and s.get('id'):
                out[s['idx']] = s['id']
        if out:
            print(f'曲目 id 映射：{p}（{len(out)} 条）')
            return out
    return {}


def num(v, cast=float):
    try:
        if isinstance(v, str) and (v.strip() == '' or v.strip().upper() == 'NULL'):
            return None
        return cast(float(v))
    except (TypeError, ValueError):
        return None


def main():
    if not os.path.isfile(SRC):
        print(f'找不到查分表：{SRC}')
        return 2
    sh = xlrd.open_workbook(SRC).sheet_by_index(0)
    header = [str(sh.cell_value(0, c)).strip() for c in range(sh.ncols)]
    print('表头：', header[:14])
    if header[:8] != ['idx', '曲目', '曲包', '等级', '版本', '难度', '定数', '分数']:
        print('！表头不是预期的 8 列顺序，可能不是 7.3.x 的查分表')
        return 3

    charts = []
    for r in range(1, sh.nrows):
        idx = num(sh.cell_value(r, 0), int)
        title = str(sh.cell_value(r, 1)).strip()
        if idx is None or not title:
            continue
        charts.append({
            'idx': idx,
            'title': title,
            'pack': str(sh.cell_value(r, 2)).strip(),
            'level': num(sh.cell_value(r, 3), int),
            'version': str(sh.cell_value(r, 4)).strip(),
            'rc': num(sh.cell_value(r, 5), int),
            'const': num(sh.cell_value(r, 6), float),
            'score': num(sh.cell_value(r, 7), int),      # -1 = 理论值标记
            'notes': num(sh.cell_value(r, 9), int),      # J 列 物量
        })

    # 同一首歌的多个难度合并成一首曲目（网页按 idx 分组）
    songs = {}
    for c in charts:
        s = songs.setdefault(c['idx'], {
            'idx': c['idx'], 'id': str(c['idx']), 'title': c['title'], 'pack': c['pack'],
            'version': c['version'], 'diff': [],
        })
        s['diff'].append({
            'rc': c['rc'], 'const': c['const'], 'notes': c['notes'],
            'level': c['level'], 'score': c['score'],
        })
    songs = [songs[k] for k in sorted(songs)]
    stems = {os.path.splitext(f)[0] for f in os.listdir(JACKET_DIR)} if os.path.isdir(JACKET_DIR) else set()
    game_ids = load_game_ids({s['idx'] for s in songs})
    jacket_missing = []
    for s in songs:
        s['diff'].sort(key=lambda d: d['rc'])
        stem = jacket_stem(s['title'], stems, game_ids.get(s['idx']))
        s['jacket'] = stem
        if not stem:
            jacket_missing.append(s['title'])

    meta = {
        'source': os.path.basename(SRC),
        'gameVersion': GAME_VERSION,
        'songCount': len(songs),
        'chartCount': len(charts),
        'scoredCount': sum(1 for c in charts if c['score'] is not None),
        'pmCount': sum(1 for c in charts if c['score'] == -1),
        'ratingNames': RATING_NAME,
    }
    out_dir = os.path.join(ROOT, 'data')
    os.makedirs(os.path.join(out_dir, 'players'), exist_ok=True)
    songs_path = os.path.join(out_dir, 'songs.json')
    with open(songs_path, 'w', encoding='utf-8') as f:
        json.dump({'meta': meta, 'songs': songs}, f, ensure_ascii=False, separators=(',', ':'))

    scores = []
    for c in charts:
        if c['score'] is None:
            continue
        # 表格的 -1 = MAX（10,000,000 + 物量，每个 NOTE 多 1 分）。
        raw = c['score']
        real = (10000000 + c['notes']) if raw == -1 and c['notes'] else (10000000 if raw == -1 else raw)
        scores.append({'idx': c['idx'], 'rc': c['rc'], 'score': real, 'max': raw == -1})
    player = {'meta': {'source': os.path.basename(SRC), 'gameVersion': GAME_VERSION,
                       'count': len(scores)}, 'scores': scores}
    pj = os.path.join(out_dir, 'players', f'{GAME_VERSION}.json')
    with open(pj, 'w', encoding='utf-8') as f:
        json.dump(player, f, ensure_ascii=False, separators=(',', ':'))

    pc = os.path.join(out_dir, 'players', f'{GAME_VERSION}.csv')
    by_key = {(c['idx'], c['rc']): c for c in charts}
    with open(pc, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['idx', 'ratingClass', 'score', 'title', 'level', 'constant', 'notes'])
        for s in scores:
            c = by_key[(s['idx'], s['rc'])]
            w.writerow([c['idx'], c['rc'], s['score'], c['title'], c['level'],
                        c['const'], c['notes']])

    print(f'{meta}')
    print(f'封面匹配 {len(songs) - len(jacket_missing)}/{len(songs)}'
          + (f'，缺 {len(jacket_missing)}：{jacket_missing[:8]}' if jacket_missing else ''))
    print(f'曲目 -> {songs_path}（{os.path.getsize(songs_path)//1024} KB）')
    print(f'成绩 -> {pj} / {pc}')
    return 0


if __name__ == '__main__':
    sys.exit(main())