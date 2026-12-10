"""从万能查分表提取「idx → 曲包名」映射，写成 data/pack_names.json。

为什么不用 songs.json 里的 pack：那是游戏内 packlist 的 id（single / base / …），
和玩家在万能查分表里看到的曲包名对不上。网页显示的曲包名统一用这份表。

用法：
    python tools/make_pack_names.py
"""
import json
import os

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TABLE = os.path.join(ROOT, 'assets', 'tables', 'Arcaea万能查分表7.3.1-模板.xlsx')
OUT = os.path.join(ROOT, 'data', 'pack_names.json')


def main():
    wb = openpyxl.load_workbook(TABLE, read_only=True, data_only=True)
    ws = wb.active
    packs = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue
        try:
            idx = int(row[0])
        except (TypeError, ValueError):
            continue
        name = row[2]
        if name is None or not str(name).strip():
            continue
        packs[str(idx)] = str(name).strip()
    wb.close()

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(packs, f, ensure_ascii=False, indent=0)
    print('写入 %s（%d 个曲包条目）' % (OUT, len(packs)))


if __name__ == '__main__':
    main()