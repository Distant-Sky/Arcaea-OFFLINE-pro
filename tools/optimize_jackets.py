#!/usr/bin/env python3
"""在 web/assets/jackets_sm 里用压缩后的封面替换原图（省掉 164MB 的完整 jpg）。

用法：
    python tools/optimize_jackets.py            # 把 assets/jackets 的 jpg 转成 jackets_sm 的 webp
（先用游戏资源提取工具把封面导出到 assets/jackets，这个脚本负责给网页生成瘦身副本。）
"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'assets', 'jackets')
DST = os.path.join(ROOT, 'assets', 'jackets_sm')
SIZE = 320
QUALITY = 82


def main():
    if not os.path.isdir(SRC):
        print(f'找不到封面目录：{SRC}')
        return 2
    os.makedirs(DST, exist_ok=True)
    n = 0
    total = 0
    for name in sorted(os.listdir(SRC)):
        if not name.lower().endswith(('.jpg', '.jpeg', '.png')):
            continue
        stem = os.path.splitext(name)[0]
        out = os.path.join(DST, stem + '.webp')
        if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(os.path.join(SRC, name)):
            total += os.path.getsize(out)
            n += 1
            continue
        with Image.open(os.path.join(SRC, name)) as im:
            im = im.convert('RGB')
            im.thumbnail((SIZE, SIZE), Image.LANCZOS)
            im.save(out, 'WEBP', quality=QUALITY, method=4)
        n += 1
        total += os.path.getsize(out)
    print(f'{n} 张缩略图 -> {DST}（{total / 1024 / 1024:.1f} MB）')
    return 0


if __name__ == '__main__':
    sys.exit(main())