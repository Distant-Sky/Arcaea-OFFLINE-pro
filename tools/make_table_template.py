"""生成可分发的万能查分表模板：保留全部曲目 / 定数 / 物量 / 等级列，清空个人成绩。

原始《Arcaea 万能查分表7.3.1.xlsx》里 H 列是本人分数、工作表名带账号昵称，
直接提供下载会泄露隐私。本脚本：
  1. 清空所有成绩类单元格（H 列分数等）
  2. 把工作表名改成中性名字
  3. 输出 assets/tables/Arcaea万能查分表7.3.1-模板.xlsx

用法：
    python tools/make_table_template.py
"""
import copy
import os
import sys

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SRC = os.path.join(os.path.expanduser('~'), 'Desktop', 'Arcaea 万能查分表7.3.1.xlsx')
OUT = os.path.join(ROOT, 'assets', 'tables', 'Arcaea万能查分表7.3.1-模板.xlsx')

# 成绩相关列（1 基）：H=分数 以及右侧由公式派生的 I~AI 列
SCORE_COL = 8


def main():
    if not os.path.isfile(SRC):
        print(f'找不到源表格：{SRC}')
        return 1
    wb = load_workbook(SRC)
    ws = wb[wb.sheetnames[0]]

    print('工作表名:', ws.sheetnames if hasattr(ws, 'sheetnames') else ws.title)
    # 找到表头行
    header_row = None
    for r in range(1, 8):
        if str(ws.cell(r, 2).value or '').strip() == '曲目':
            header_row = r
            break
    print('表头行:', header_row)

    cleared = 0
    for r in range(header_row + 1, ws.max_row + 1):
        v = ws.cell(r, SCORE_COL).value
        if v is None or v == 0:
            continue
        # 是否公式
        is_formula = isinstance(v, str) and v.startswith('=')
        ws.cell(r, SCORE_COL).value = None
        cleared += 1
        # 右侧派生列：清掉公式与缓存值
        for c in range(SCORE_COL + 1, ws.max_column + 1):
            cell = ws.cell(r, c)
            if cell.value is not None:
                cell.value = None

    # 工作表改中性名字
    old = ws.title
    ws.title = 'Arcaea'
    print(f'工作表 {old} -> {ws.title}')

    # 清掉文档属性里的作者信息
    props = wb.properties
    props.creator = ''
    props.lastModifiedBy = ''
    props.title = 'Arcaea 万能查分表模板'
    props.description = ''

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    wb.save(OUT)
    print(f'已清空 {cleared} 行成绩，输出：{OUT}')

    # 复核：确认没有残留分数
    chk = load_workbook(OUT, data_only=True)
    cws = chk[chk.sheetnames[0]]
    left = [r for r in range(1, cws.max_row + 1)
            if isinstance(cws.cell(r, SCORE_COL).value, (int, float))
            and cws.cell(r, SCORE_COL).value not in (0, None)]
    print('复核：仍带分数的行数 =', len(left))
    return 0 if not left else 2


if __name__ == '__main__':
    sys.exit(main())