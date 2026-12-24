"""校验导出成绩表：H 列写入了分数，其它一切（样式/公式/合并单元格）没被动过。

配套 tools/test_xlsx_patch.js：先跑 Node 测试生成 _test_out/export_patch_test.xlsx，
再用本脚本拿 openpyxl 复核。

用法：
    node tools/test_xlsx_patch.js
    python tools/test_xlsx_export.py [导出的 xlsx]
"""
import os
import re
import sys
import zipfile

import openpyxl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TEMPLATE = os.path.join(ROOT, 'assets', 'tables', 'Arcaea万能查分表7.3.10-模板.xlsx')
DEFAULT = os.path.join(ROOT, '_test_out', 'export_patch_test.xlsx')

PICKS = {  # 与 tools/test_xlsx_patch.js 的 picks 对应：(idx, 难度) -> 分数
    (551, 3): 9980000,
    (280, 3): 10006285,
    (547, 3): -1,
    (116, 2): 9500000,
}


def style_indices(path):
    xml = zipfile.ZipFile(path).read('xl/worksheets/sheet1.xml').decode('utf-8')
    out = {}
    for m in re.finditer(r'<c r="([A-Z]+\d+)"([^>]*)>', xml):
        s = re.search(r's="(\d+)"', m.group(2))
        out[m.group(1)] = s.group(1) if s else None
    return out


def main():
    path = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    if not os.path.isfile(path):
        print(f'找不到导出文件：{path}（先跑 node tools/test_xlsx_patch.js）')
        return 2

    ok = True

    def check(name, cond, extra=''):
        nonlocal ok
        ok = ok and bool(cond)
        print(('  ok   ' if cond else '  FAIL ') + name + (f'  [{extra}]' if extra else ''))

    z = zipfile.ZipFile(path)
    check('zip 完整（CRC 全通过）', z.testzip() is None)
    names = z.namelist()
    check('包含 styles.xml', 'xl/styles.xml' in names)
    tz = zipfile.ZipFile(TEMPLATE)
    check('styles.xml 与模板逐字节一致',
          z.read('xl/styles.xml') == tz.read('xl/styles.xml'),
          f'{len(z.read("xl/styles.xml"))} bytes')

    a, b = style_indices(TEMPLATE), style_indices(path)
    diffs = [k for k in a if a.get(k) != b.get(k)]
    check('所有单元格样式索引与模板一致', not diffs, f'{len(a)} 个单元格，差异 {len(diffs)}')

    wb = openpyxl.load_workbook(path, data_only=False)
    ws = wb.active
    check('工作表名', ws.title == 'Arcaea', ws.title)
    # 按谱面定位行：模板按定数排序，补定数/加新曲后行号会变化，不能写死 H247 之类
    twb = openpyxl.load_workbook(TEMPLATE, data_only=False)
    tws = twb.active
    template_rows = {}
    for r in range(2, tws.max_row + 1):
        idx = tws.cell(r, 1).value
        if isinstance(idx, float) and idx.is_integer():
            idx = int(idx)
        key = (idx, tws.cell(r, 6).value)
        if key in PICKS:
            template_rows[key] = r
    for (idx, rc), want in PICKS.items():
        r = template_rows.get((idx, rc))
        if r is None:
            check(f'模板里找不到 idx={idx} rc={rc}', False)
            continue
        ref = f'H{r}'
        got = ws[ref].value
        check(f'{ref} (idx={idx} rc={rc}) = {want}', got == want, f'实际 {got}')
    check('I2 公式还在', isinstance(ws['I2'].value, str) and ws['I2'].value.startswith('='))
    check('N2 公式还在', isinstance(ws['N2'].value, str) and ws['N2'].value.startswith('='))
    check('合并单元格 187 处', len(ws.merged_cells.ranges) == 187, len(ws.merged_cells.ranges))
    check('自动筛选 A1:N1917', ws.auto_filter.ref == 'A1:N1917', ws.auto_filter.ref)
    check('H 列数字格式保留', ws['H2'].number_format == '0_);"MAX!!"', ws['H2'].number_format)
    check('G2 渐变填充还在', ws['G2'].fill.fill_type in ('gradient', 'path'), ws['G2'].fill.fill_type)

    print('\n结果：' + ('全部通过' if ok else '有失败项'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())