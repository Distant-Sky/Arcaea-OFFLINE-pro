"""从 .aff 谱面文件独立计算物量（NOTE 数），用于交叉验证服务器 / 曲库物量。

Arcaea 物量统计规则（官方判定：
  物量 = 判定点数 = 每个可判定的 NOTE
    tap      : 地面单点        1
    hold     : 长条            1
    arc      : 天空弧；**不带 arctap 的 arc 也计 1**（弧起点算一次判定）
               带 arctap 的 arc：arc 本身 + 每个 arctap 各计 1
    arctap   : 写在 arc 的 [] 里，每个计 1
    timing   : 不计
    fader    : 不计（只是演出效果）
"""
import os
import re
import sys

ARC_RE = re.compile(r'^arc\(([^)]*)\)\s*(?:\[(.*?)\])?\s*;?\s*$')
ARCTAP_RE = re.compile(r'arctap\(\s*(-?\d+)\s*\)')


def count_notes(path):
    """返回 (物量, 明细 dict)"""
    txt = open(path, encoding='utf-8', errors='replace').read()
    detail = {'tap': 0, 'hold': 0, 'arc': 0, 'arctap': 0}
    for raw in txt.splitlines():
        line = raw.strip()
        if not line or line.startswith('-') or line.startswith('AudioOffset'):
            continue
        if line.startswith('timing('):
            continue
        if line.startswith('arc('):
            m = ARC_RE.match(line)
            if m:
                detail['arc'] += 1
                inner = m.group(2) or ''
                detail['arctap'] += len(ARCTAP_RE.findall(inner))
            continue
        if line.startswith('hold('):
            detail['hold'] += 1
            continue
        if line.startswith('(arc'):
            continue
        # 地面单点形如 (1200,1);
        if re.match(r'^\(\s*-?\d+', line):
            detail['tap'] += 1
            continue
    total = detail['tap'] + detail['hold'] + detail['arc'] + detail['arctap']
    return total, detail


def scan_dir(base):
    """返回 {relpath: (notes, detail)}"""
    out = {}
    for root, _dirs, files in os.walk(base):
        for f in files:
            if not f.endswith('.aff'):
                continue
            p = os.path.join(root, f)
            try:
                out[p] = count_notes(p)
            except Exception as e:
                out[p] = (None, {'error': str(e)})
    return out


if __name__ == '__main__':
    # 用法：python tools/aff_notes.py <游戏 songs 目录的路径>
    if len(sys.argv) < 2:
        print('用法：python tools/aff_notes.py <游戏 assets/songs 目录>')
        raise SystemExit(1)
    base = sys.argv[1]
    res = scan_dir(base)
    print(f'{base}: {len(res)} 个谱面')
    for p, (n, d) in list(res.items())[:5]:
        print(f'  {os.path.relpath(p, base)} -> {n}  {d}')