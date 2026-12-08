#!/usr/bin/env python3
"""把旧版查分表（.xls / .xlsx）里的成绩继承到新版本查分表。

做法：
  1. 以新版空白表（如同一系列的 Arcaea 万能查分表空白版）为底，保留它全部公式与格式；
  2. 逐行读旧表，按 (idx, 难度) 匹配新表的行；idx 变了就退回 (曲名, 定数)；
     等级列沿用一个确定的规则：新表有该行就用新表的等级，否则用旧表等级，再否则 round(定数*2)；
  3. 把分数写进 H 列（-1 保持理论值标记），其余列全是公式，打开表格即自动重算；
  4. 输出新的 .xlsx，并用本机 WPS/Excel 的 COM 转一份 .xls（失败就只出 xlsx）。

用法：
    python upgrade_scoretable.py                       # 默认：桌面 6.13.2 → 7.3.0 空白表
    python upgrade_scoretable.py 旧表 新空白表 输出.xlsx
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DESKTOP = os.path.join(os.path.expanduser('~'), 'Desktop')
# 空白模板放在 tools/素材与脚本/（迁移后的统一素材目录）
MAT_DIR = os.path.join(os.path.dirname(ROOT), '素材与脚本')
DEFAULT_OLD = os.path.join(DESKTOP, 'Arcaea 万能查分表6.13.2.xls')
DEFAULT_TPL = os.path.join(MAT_DIR, 'Arcaea 万能查分表7.3.0空白.xlsx')
DEFAULT_OUT = os.path.join(DESKTOP, 'Arcaea 万能查分表7.3.1.xlsx')


def read_old(path):
    """返回 [{'idx','title','diff','const','level','score'}]；-1 保留为理论值标记"""
    rows = []
    if path.lower().endswith('.xls'):
        import xlrd
        sh = xlrd.open_workbook(path).sheet_by_index(0)
        for r in range(1, sh.nrows):
            def cell(c):
                v = sh.cell_value(r, c)
                if isinstance(v, str):
                    v = v.strip()
                    if v == '' or v.upper() == 'NULL':
                        return None
                return v
            title = cell(1)
            if not title:
                continue
            rows.append({'idx': cell(0), 'title': title, 'diff': cell(5),
                         'const': cell(6), 'level': cell(3), 'score': cell(7)})
    else:
        import openpyxl
        ws = openpyxl.load_workbook(path, data_only=True).active
        for r in range(2, ws.max_row + 1):
            vals = [ws.cell(r, c).value for c in range(1, 9)]
            if not vals[1]:
                continue
            if isinstance(vals[6], str) and vals[6].strip().upper() == 'NULL':
                vals[6] = None
            rows.append({'idx': vals[0], 'title': vals[1], 'diff': vals[5],
                         'const': vals[6], 'level': vals[3], 'score': vals[7]})
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    for row in rows:
        row['idx'] = int(num(row['idx'])) if num(row['idx']) is not None else None
        row['diff'] = int(num(row['diff'])) if num(row['diff']) is not None else None
        row['const'] = num(row['const'])
        row['level'] = int(num(row['level'])) if num(row['level']) is not None else None
        s = num(row['score'])
        row['score'] = int(round(s)) if s is not None else None
    return [r for r in rows if r['diff'] is not None]


def build_map(rows):
    """旧的成绩 -> (idx,diff) 索引，以及按 (曲名,diff) 的兜底索引"""
    by_key, by_title = {}, {}
    for row in rows:
        score = row['score']
        if score is None or (score not in (-1,) and score <= 0):
            continue
        if row['idx'] is not None:
            by_key.setdefault((row['idx'], row['diff']), score)
        by_title.setdefault((str(row['title']).strip(), row['diff']), []).append((row['const'], score))
    return by_key, by_title


def migrate(old_path, tpl_path, out_path):
    import openpyxl
    from openpyxl.utils import get_column_letter

    wb = openpyxl.load_workbook(tpl_path)
    ws = wb.active

    old_rows = read_old(old_path)
    by_key, by_title = build_map(old_rows)

    # 新表等级表：用来给“新表里没有等级”的行兜底
    new_levels = {}
    for r in range(2, ws.max_row + 1):
        idx, diff, lv = ws.cell(r, 1).value, ws.cell(r, 6).value, ws.cell(r, 4).value
        if idx is None or diff is None:
            continue
        if lv is not None:
            new_levels[(int(idx), int(diff))] = int(lv)

    written = matched_by_idx = matched_by_title = 0
    missing_const = []
    for r in range(2, ws.max_row + 1):
        idx, title, diff = ws.cell(r, 1).value, ws.cell(r, 2).value, ws.cell(r, 6).value
        const = ws.cell(r, 7).value
        if idx is None or diff is None:
            continue
        key = (int(idx), int(diff))
        score = by_key.get(key)
        if score is not None:
            matched_by_idx += 1
        else:
            cand = by_title.get((str(title).strip(), int(diff)))
            if cand:
                # 同曲同难度下若有多条，优先定数相同的那条
                pick = None
                for c, s in cand:
                    if c is not None and const is not None and abs(float(c) - float(const)) < 1e-6:
                        pick = s
                        break
                if pick is None:
                    pick = cand[0][1]
                score = pick
                matched_by_title += 1
        # 等级列：新表有就用新表，否则沿用旧表，再否则由定数推算
        lv = new_levels.get(key)
        if lv is None:
            old_lv = next((x['level'] for x in old_rows
                           if x['idx'] == int(idx) and x['diff'] == int(diff)), None)
            if old_lv is None:
                old_lv = next((x['level'] for x in old_rows
                               if str(x['title']).strip() == str(title).strip()
                               and x['diff'] == int(diff) and x['level']), None)
            if old_lv is None and const:
                old_lv = int(round(float(const) * 2))
            if old_lv is not None:
                ws.cell(r, 4).value = int(old_lv)
        if const is None or float(const) <= 0:
            missing_const.append((idx, title, diff))
        if score is not None:
            ws.cell(r, 8).value = int(score)
            written += 1

    # 版本标记
    for row in ws.iter_rows(min_row=1, max_row=40, min_col=1, max_col=36):
        for cell in row:
            if isinstance(cell.value, str) and '游戏版本：' in cell.value:
                cell.value = '游戏版本：7.3.1'

    wb.save(out_path)
    print(f'旧表成绩 {sum(1 for v in by_key.values() if v)} 个（按 idx/diff）')
    print(f'写入 {written} 行：idx 直接命中 {matched_by_idx}，按曲名兜底 {matched_by_title}')
    if missing_const:
        print('定数缺失行（公式会按 0 处理）：', missing_const[:8])
    return out_path


def com_convert(src, dst, file_format=56):
    """用本机 WPS/Excel 转 .xls（56 = xls）"""
    import subprocess
    script = (
        "$ErrorActionPreference='Stop';$app=$null;"
        "foreach($id in @('KET.Application','Excel.Application')){"
        " try{ $app=New-Object -ComObject $id; break }catch{} }"
        "if(-not $app){ throw 'WPS/Excel COM not available' };"
        "$app.Visible=$false; $app.DisplayAlerts=$false;"
        f"$wb=$app.Workbooks.Open('{src}');"
        f"$wb.SaveAs('{dst}',{file_format});"
        "$wb.Close($false);$app.Quit()"
    )
    out = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=240)
    if out.returncode != 0 or not os.path.isfile(dst):
        raise RuntimeError((out.stderr or out.stdout or '').strip()[:400])
    return dst


def main():
    old = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OLD
    tpl = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_TPL
    out = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_OUT
    if not os.path.isfile(old):
        print(f'找不到旧表：{old}')
        return 2
    if not os.path.isfile(tpl):
        print(f'找不到新表模板：{tpl}')
        return 2
    xlsx_out = out if out.lower().endswith('.xlsx') else os.path.splitext(out)[0] + '.xlsx'
    migrate(old, tpl, xlsx_out)
    print(f'已生成 {xlsx_out}')
    xls_out = os.path.splitext(xlsx_out)[0] + '.xls'
    try:
        com_convert(xlsx_out, xls_out, 56)
        print(f'已生成 {xls_out}')
    except Exception as exc:
        print(f'（.xls 转换失败，只保留 xlsx）：{exc}')
    return 0


if __name__ == '__main__':
    sys.exit(main())