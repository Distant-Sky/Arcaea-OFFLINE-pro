"""生成 data/pack_names.json：曲包显示名映射。

为什么不用 songs.json 里的 pack：那是游戏内 packlist 的名字，偶尔和玩家
在万能查分表上看到的叫法对不上（比如 single 在表里叫 Memory Archive，
联动曲包带章节名）。网页显示的曲包名统一用这份表，规则：

  1. 万能查分表「曲包」列优先（idx -> 名字，逐行原样保留）
  2. 查分表里没有的曲包，才用 packlist 的英文名（data/packlist.json）
  3. 两边都没有，退回 pack id

输出结构：
  {
    "songs": {"280": "Final Verdict", ...},        # idx -> 查分表上的曲包名
    "packs": {"single": "Memory Archive", ...}     # 曲包 id -> 显示名（众数）
  }

用法：
    python tools/make_pack_names.py [songlist 所在目录]
"""
import json
import os
import sys
from collections import Counter, OrderedDict

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TABLE = os.path.join(ROOT, 'assets', 'tables', 'Arcaea万能查分表7.3.10-模板.xlsx')
PACKLIST = os.path.join(ROOT, 'data', 'packlist.json')
OUT = os.path.join(ROOT, 'data', 'pack_names.json')

MAT_DIR = os.path.join(os.path.dirname(ROOT), '素材与脚本')


def songlist_path():
    arg = sys.argv[1] if len(sys.argv) > 1 else None
    for d in ([arg] if arg else []) + [MAT_DIR, ROOT]:
        p = os.path.join(os.path.abspath(d), 'songlist.json')
        if os.path.isfile(p):
            return p
    return None


def load_table_packs():
    """idx -> 万能查分表里的「曲包」列"""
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
        packs[idx] = str(name).strip()
    wb.close()
    return packs


def main():
    slp = songlist_path()
    if not slp:
        print('找不到 songlist.json')
        return 1
    songs = json.load(open(slp, encoding='utf-8'))['songs']

    table = load_table_packs()
    packlist = {}
    if os.path.isfile(PACKLIST):
        packlist = json.load(open(PACKLIST, encoding='utf-8'))

    # idx -> 曲包 id（songlist 的 set；极少数老谱面只有 purchase）
    song_set = {}
    for s in songs:
        pid = s.get('set') or s.get('purchase') or ''
        song_set[s['idx']] = pid

    # 每个曲包 id 在查分表里的名字：取众数（同分取 idx 最小的那条）
    votes = {}
    first_seen = {}
    for idx in sorted(table):
        pid = song_set.get(idx)
        if not pid:
            continue
        votes.setdefault(pid, Counter())[table[idx]] += 1
        first_seen.setdefault((pid, table[idx]), idx)
    packs = OrderedDict()
    no_table = []
    for pid in sorted(votes):
        names = votes[pid]
        best = max(names.items(), key=lambda kv: (kv[1], -first_seen[(pid, kv[0])]))[0]
        packs[pid] = best
        if len(names) > 1:
            print(f'  ! 曲包 {pid} 在查分表里有多个名字 {dict(names)}，取 {best!r}')
    for pid in sorted(set(song_set.values())):
        if not pid or pid in packs:
            continue
        no_table.append(pid)
        if pid in packlist:
            packs[pid] = packlist[pid]
        else:
            packs[pid] = pid

    # 输出：songs 保留查分表逐行原名，packs 是包级兜底
    payload = OrderedDict()
    payload['songs'] = OrderedDict((str(k), table[k]) for k in sorted(table))
    payload['packs'] = packs

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=0)

    print(f'查分表逐行曲包名：{len(table)} 条')
    print(f'曲包 id 映射：{len(packs)} 个（查分表没收录的包：{no_table or "无"}）')
    print(f'写入 {OUT}')
    return 0


if __name__ == '__main__':
    sys.exit(main())