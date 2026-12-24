"""生成可分发的万能查分表模板：保留全部曲目 / 定数 / 物量 / 等级列和原表格样式。

原始查分表（如《Arcaea 万能查分表7.3.10.xlsx》）里 H 列是本人分数、工作表名带账号昵称，
直接提供下载会泄露隐私。本脚本只做最小改动：
  1. 清空 H 列（分数）——★ 其它列一律不动：
     I~N 的 ptt/准度/评价分公式、P~Y 的等级统计、AC~AI 的爬梯计算器都保留，
     否则模板里大多数行没有公式，玩家填了分数也看不到 ptt。
  2. 把工作表名改成中性名字（不用账号昵称）
  3. 清掉文档属性里的作者信息
  4. 输出 assets/tables/Arcaea万能查分表7.3.10-模板.xlsx

默认源文件是 更新查分表.py 在「素材与脚本」目录生成的空白表；也可以用第一个参数
手动指定桌面上的原版查分表。

样式/颜色来自源表的单元格样式（fills / gradients / fonts / borders），
openpyxl 只是改单元格的值，样式原样保留；workbook 的 fullCalcOnLoad
也会带上，Excel 打开时按 H 列重算所有公式。

用法：
    python tools/make_table_template.py [源 xlsx]
"""
import os
import sys

from openpyxl import load_workbook

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VERSION = '7.3.10'
MAT_DIR = os.path.join(os.path.dirname(ROOT), '素材与脚本')

OUT = os.path.join(ROOT, 'assets', 'tables',
                   f'Arcaea万能查分表{VERSION}-模板.xlsx')

# 优先用命令行传入的源文件；否则用 更新查分表.py 生成的空白表；
# 再退回桌面上的同版本原版表（老流程）。
_candidates = []
if len(sys.argv) > 1:
    _candidates.append(sys.argv[1])
_candidates.append(os.path.join(MAT_DIR, f'Arcaea 万能查分表{VERSION}空白.xlsx'))
_candidates.append(os.path.join(os.path.expanduser('~'), 'Desktop',
                                f'Arcaea 万能查分表{VERSION}.xlsx'))
SRC = next((p for p in _candidates if os.path.isfile(p)), _candidates[0])

# 成绩列（1 基）：H=分数。只清这一列，右侧派生列全部保留公式。
SCORE_COL = 8


def main():
    if not os.path.isfile(SRC):
        print(f'找不到源表格：{SRC}')
        return 1
    wb = load_workbook(SRC)
    ws = wb[wb.sheetnames[0]]

    header_row = None
    for r in range(1, 8):
        if str(ws.cell(r, 2).value or '').strip() == '曲目':
            header_row = r
            break
    if header_row is None:
        print('源表格里找不到「曲目」表头')
        return 2

    cleared = 0
    for r in range(header_row + 1, ws.max_row + 1):
        v = ws.cell(r, SCORE_COL).value
        if v is None:
            continue
        ws.cell(r, SCORE_COL).value = None
        cleared += 1

    old = ws.title
    ws.title = 'Arcaea'

    props = wb.properties
    props.creator = ''
    props.lastModifiedBy = ''
    props.title = 'Arcaea 万能查分表模板'
    props.description = ''

    # 打开文件就重算全部公式（源表本来就有，这里确保不会丢）
    try:
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    wb.save(OUT)
    print(f'工作表 {old} -> {ws.title}')
    print(f'清空 {cleared} 行分数，输出：{OUT}')

    # 复核：分数已清空、公式都在、样式还在
    chk = load_workbook(OUT, data_only=False)
    cws = chk[chk.sheetnames[0]]
    left = [r for r in range(header_row + 1, cws.max_row + 1)
            if cws.cell(r, SCORE_COL).value not in (None, '')]
    f_ptt = sum(1 for r in range(header_row + 1, cws.max_row + 1)
                if isinstance(cws.cell(r, 9).value, str) and str(cws.cell(r, 9).value).startswith('='))
    f_loss = sum(1 for r in range(header_row + 1, cws.max_row + 1)
                 if isinstance(cws.cell(r, 14).value, str) and str(cws.cell(r, 14).value).startswith('='))
    chk.close()
    print(f'复核：残留分数 {len(left)} 行 / ptt 公式 {f_ptt} 行 / 失分数公式 {f_loss} 行')
    return 0 if not left else 2


if __name__ == '__main__':
    sys.exit(main())