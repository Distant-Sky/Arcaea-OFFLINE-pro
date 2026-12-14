#!/usr/bin/env python3
"""导出 Web 查分表所需的数据包（data.json）。

数据来源（按优先级）：
  * 曲目元数据：songlist.json（官方曲目表，含 idx / title / set / bg / version / difficulties）
  * 谱面定数、物量：parsedconstant.csv，缺失时退回 constant.csv
  * 曲包名：data/pack_names.json（万能查分表的「曲包」列，按曲包 id 做映射；
    这个文件不存在才退回 wiki 缓存 / set id）
  * INS 难度：songlist 里 ratingClass=3 且带 ratingClassAlias 的谱面，标成 ins
只导出公开的谱面信息，不含任何玩家成绩。
"""
import json
import csv
import os
import sys
import re
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# 数据源目录：songlist.json / parsedconstant.csv 等素材
# 优先级：命令行参数 > 素材与脚本目录 > 程序所在目录
MAT_DIR = os.path.join(os.path.dirname(ROOT), '素材与脚本')
arg = sys.argv[1] if len(sys.argv) > 1 else None
if arg:
    SRC = os.path.abspath(arg)
elif os.path.isdir(MAT_DIR):
    SRC = MAT_DIR
else:
    SRC = ROOT

RATING_NAME = {0: 'PAST', 1: 'PRESENT', 2: 'FUTURE', 3: 'BEYOND', 4: 'ETERNAL'}
# 已有版本万能查分表里的「等级」列（有就沿用，8.2~8.9 这类档位只看定数判断不出来）
LEVEL_SOURCES = [
    os.path.join(os.path.expanduser('~'), 'Desktop', 'Arcaea 万能查分表6.13.2.xls'),
]


def load_table_levels(path):
    """从旧版查分表读 {(idx, ratingClass): 等级列}"""
    if not os.path.isfile(path):
        return {}
    try:
        import xlrd
    except ImportError:
        print(f'（跳过 {os.path.basename(path)}：没装 xlrd）')
        return {}
    sh = xlrd.open_workbook(path).sheet_by_index(0)
    header = [str(sh.cell_value(0, c)).strip() for c in range(sh.ncols)]
    try:
        c_idx, c_lv, c_diff = header.index('idx'), header.index('等级'), header.index('难度')
    except ValueError:
        return {}
    out = {}
    for r in range(1, sh.nrows):
        def num(c):
            try:
                return int(float(sh.cell_value(r, c)))
            except (TypeError, ValueError):
                return None
        idx, lv, rc = num(c_idx), num(c_lv), num(c_diff)
        if idx is None or lv is None or rc is None or lv <= 0:
            continue
        out[(idx, rc)] = lv
    return out


def load_constant(src):
    """返回 {(idx, ratingClass): (constant, notes)}"""
    out = {}
    p_con = os.path.join(src, 'parsedconstant.csv')
    if os.path.isfile(p_con):
        with open(p_con, encoding='utf-8-sig') as f:
            for row in csv.DictReader(f):
                key = (int(row['idx']), int(row['ratingclass']))
                out[key] = (float(row['constant']), int(row['notes']))
    if not out:
        p_con = os.path.join(src, 'constant.csv')
        if os.path.isfile(p_con):
            with open(p_con, encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    key = (int(row['idx']), int(row['难度']))
                    out[key] = (float(row['定数']), int(row['物量']))
    return out


def load_pack_names():
    """曲包显示名：万能查分表优先，其次 packlist，最后 wiki 缓存 / set id。

    data/pack_names.json 由 tools/make_pack_names.py 生成（packs 段是
    「曲包 id -> 显示名」：查分表里该包所有曲目的名字取众数，查分表没有
    这个包时才用 data/packlist.json 的英文名）。
    """
    p = os.path.join(ROOT, 'data', 'pack_names.json')
    if not os.path.isfile(p):
        return {}
    try:
        data = json.load(open(p, encoding='utf-8'))
    except Exception as e:
        print(f'（pack_names.json 读取失败：{e}，退回 wiki 缓存）')
        return {}
    packs = data.get('packs') if isinstance(data, dict) else None
    if isinstance(packs, dict):
        return packs
    # 旧格式：只有 idx -> 名字，没有包级映射
    return {}


def load_packs(src):
    """曲包显示名兜底：wiki 缓存，其次回退为 set id"""
    packs = {}
    for name in ('wiki_packs_cache.json', 'wiki_cache.json'):
        p = os.path.join(src, name)
        if not os.path.isfile(p):
            continue
        try:
            data = json.load(open(p, encoding='utf-8'))
        except Exception:
            continue
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, dict):
                    packs[k] = v.get('name') or v.get('title') or k
                elif isinstance(v, str):
                    packs[k] = v
        elif isinstance(data, list):
            for v in data:
                if isinstance(v, dict):
                    key = v.get('id') or v.get('set')
                    if key:
                        packs[key] = v.get('name') or key
        if packs:
            break
    return packs


def main():
    sl = os.path.join(SRC, 'songlist.json')
    if not os.path.isfile(sl):
        print(f'找不到 {sl}')
        return 2
    songs = json.load(open(sl, encoding='utf-8'))['songs']
    consts = load_constant(SRC)
    pack_names = load_pack_names()
    wiki_packs = load_packs(SRC)
    print(f'曲包名映射 {len(pack_names)} 个（查分表优先，packlist 兜底）')
    table_levels = {}
    for p in LEVEL_SOURCES:
        table_levels.update(load_table_levels(p))
    print(f'从查分表读到等级 {len(table_levels)} 条')

    out_songs = []
    missing = 0
    from_table = 0
    ins_count = 0
    for s in songs:
        # ★ 不能拿 songlist_hidden 当作「这首歌不存在」。
        #   它只表示「不在曲目列表里展示」——隐藏解锁曲（如 testify 这类
        #   隐藏 Boss 曲）也是能玩、能出分的，跳过就会从曲库里凭空消失，
        #   导致玩家有成绩却匹配不上（表现为「导入成功但少歌」）。
        #   真正要排除的是已被官方删除的曲目（deleted=True，只有 id 没有难度）。
        if s.get('deleted'):
            continue
        if not (s.get('difficulties') or []):
            continue
        title = s.get('title_localized') or {}
        name = title.get('en') or title.get('ja') or s.get('id')
        diffs = []
        jacket_override = {}
        for d in s.get('difficulties', []):
            rc = d.get('ratingClass')
            const, notes = consts.get((s['idx'], rc), (None, None))
            if const is None:
                missing += 1
            lv = table_levels.get((s['idx'], rc))
            if lv is not None:
                from_table += 1
            # BYD / ETR 等难度可能是另一首歌：曲名、封面都可能独立
            title_ov = (d.get('title_localized') or {}).get('en')
            if d.get('jacketOverride'):
                jacket_override[rc] = True
            entry = {
                'rc': rc,
                'const': const if const is not None else d.get('rating', 0),
                'notes': notes if notes is not None else 0,
                'designer': d.get('chartDesigner', ''),
                'level': lv,
                'titleOverride': title_ov,
                'bgOverride': d.get('bg'),
            }
            # INS（Inscribed）：本质是特殊的 BYD 谱面（ratingClass 仍是 3，
            # 用 ratingClassAlias 标注）。统计归 BYD，只有 UI 换成 INS。
            if rc == 3 and d.get('ratingClassAlias'):
                entry['ins'] = True
                ins_count += 1
            diffs.append(entry)
        set_id = s.get('set') or ''
        out_songs.append({
            'idx': s['idx'],
            'id': s['id'],
            'title': name,
            'titles': title,
            'artist': s.get('artist', ''),
            'set': set_id,
            # 曲包显示名：查分表优先 -> packlist -> wiki 缓存 -> set id
            'pack': pack_names.get(set_id) or wiki_packs.get(set_id) or set_id,
            'version': s.get('version', ''),
            'bpm': s.get('bpm_base', s.get('bpm', '')),
            'bg': s.get('bg') if isinstance(s.get('bg'), str) else 'world',
            'bgInverse': s.get('bg_inverse') if isinstance(s.get('bg_inverse'), str) else None,
            'side': s.get('side', 0),
            'date': s.get('date', 0),
            # 该曲哪些难度有独立封面（key 是 rc）
            'jacketOverride': jacket_override or None,
            # 曲封文件名主干：游戏里用 song id
            'jacket': s.get('id'),
            'diff': diffs,
        })

    out_songs.sort(key=lambda x: (x['version'].split('.'), x['idx']))
    payload = {
        'meta': {
            'source': os.path.basename(SRC),
            'songCount': len(out_songs),
            'missingConstant': missing,
            'levelFromTable': from_table,
            'insCount': ins_count,
            'ratingNames': RATING_NAME,
        },
        'songs': out_songs,
    }
    dst = os.path.join(os.path.dirname(HERE), 'data', 'songs.json')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
    print(f'曲目 {len(out_songs)} 首 -> {dst} ({os.path.getsize(dst) // 1024} KB)')
    print(f'缺定数谱面 {missing} 个')

    # ★ 把服务器额外物量补回去。
    #   songlist.json 里没有这个信息（它是 scan_srv_notes.py 扫官方榜单得到的），
    #   而本脚本每次都是彻底重新生成 songs.json——不补这一步，导出一次
    #   就会把全部异常物量抹掉，界面上「物量异常+N」和总览清单整块消失。
    try:
        sys.path.insert(0, HERE)
        from scan_srv_notes import apply_cache
        n_srv = apply_cache()
        print(f'异常物量 {n_srv} 个谱面（来自 srv_notes_cache.json）')
    except Exception as e:
        print(f'（未能补回异常物量：{type(e).__name__}: {e}）')
        print('  如需要请单独运行：python tools/scan_srv_notes.py --apply')

    return 0


if __name__ == '__main__':
    sys.exit(main())