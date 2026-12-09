"""生成裁剪后的 PST 徽章素材：去掉左侧游戏 UI 延伸条。

原素材 293x124，主体（蓝色菱形）从 x≈146 开始，
左侧 x<146 是游戏难度选择器的延伸装饰条，在卡片里会多出一大块。

做法：
  1. 从 x=146 裁到右边缘 -> 147x124
  2. 按 PRS/FTR 的宽高比补齐左右透明留白，保持主体视觉大小不变
  3. 输出到 difficulty_selector_0_trimmed.png，不覆盖原图
"""
import os

from PIL import Image

BASE = os.path.join(r'D:\apk\tools\查分表网站', 'assets', 'img', 'layouts')
SRC = os.path.join(BASE, 'difficulty_selector_0.png')
DST = os.path.join(BASE, 'difficulty_selector_0_trimmed.png')

# 主体左边界（蓝色菱形起点）
CUT_X = 146

im = Image.open(SRC).convert('RGBA')
w, h = im.size
body = im.crop((CUT_X, 0, w, h))
bw, bh = body.size
print('  原素材 %dx%d -> 裁掉左侧 %dpx -> %dx%d' % (w, h, CUT_X, bw, bh))

# 与其他难度保持同一宽高比：FTR/BYD 是 209x124 = 1.685
target_w = round(h * 209 / 124)
canvas = Image.new('RGBA', (target_w, h), (0, 0, 0, 0))
x0 = (target_w - bw) // 2
canvas.paste(body, (x0, max(0, (h - bh) // 2)), body)
canvas.save(DST)
print('  输出 %s  %dx%d  ratio=%.3f（对齐 FTR）'
      % (os.path.basename(DST), canvas.size[0], canvas.size[1],
         canvas.size[0] / canvas.size[1]))

# 一并处理 selected 变体（如果有）
for variant in ['difficulty_selector_0_selected.png']:
    p = os.path.join(BASE, variant)
    if not os.path.exists(p):
        continue
    v = Image.open(p).convert('RGBA')
    if v.size != im.size:
        print('  跳过 %s（尺寸 %s 与主图不同）' % (variant, v.size))
        continue
    vb = v.crop((CUT_X, 0, v.size[0], v.size[1]))
    cv = Image.new('RGBA', (target_w, h), (0, 0, 0, 0))
    cv.paste(vb, (x0, max(0, (h - vb.size[1]) // 2)), vb)
    out = p.replace('.png', '_trimmed.png')
    cv.save(out)
    print('  输出 %s' % os.path.basename(out))