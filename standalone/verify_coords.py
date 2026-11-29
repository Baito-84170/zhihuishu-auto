# -*- coding: utf-8 -*-
"""
坐标校准验证：UIA 给的坐标 → 截取该区域 → 看图确认位置对不对
如果 DPI 缩放有问题，截出来的图会是空白或错位。
"""
import sys
import os
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import ScreenReader

try:
    from PIL import ImageGrab
except ImportError:
    print('需要 pillow')
    sys.exit(1)

out_dir = os.path.dirname(os.path.abspath(__file__))

reader = ScreenReader('edge')
if not reader.connect():
    print('❌ 连不上浏览器')
    sys.exit(1)

print(f'窗口: {(reader.win.Name or "").replace(chr(0x200b), "")[:60]}')

# 关键：窗口被遮挡时 UIA 照样能读，但截图只能截到最上层。
# 必须先把浏览器提到前台，坐标校验才有意义。
print('把 Edge 提到前台…')
reader.activate()
import time
time.sleep(1.2)

items = reader.read()
print(f'读到 {len(items)} 个文本节点')

# 挑几个特征明显的
wanted = ['蔡雨泽', '国家安全教育', '测试', '第一章', '菜单']
picked = []
for w in wanted:
    for it in items:
        if it['text'].strip() == w or (w in it['text'] and len(it['text']) < 30):
            picked.append(it)
            break

if not picked:
    print('没有找到可校准的元素')
    sys.exit(1)

print(f'\n校准 {len(picked)} 个元素，截图保存中…\n')
for i, it in enumerate(picked, 1):
    pad = 30
    box = (max(0, it['x'] - pad), max(0, it['y'] - pad),
           it['x'] + it['w'] + pad, it['y'] + it['h'] + pad)
    img = ImageGrab.grab(bbox=box)
    fn = os.path.join(out_dir, f'verify_{i}.png')
    img.save(fn)
    print(f'  [{i}] "{it["text"][:20]}" UIA坐标=({it["x"]},{it["y"]},{it["w"]}x{it["h"]})')
    print(f'      截图区域={box} → {os.path.basename(fn)}  尺寸={img.size}')

# 同时截全屏做参照
full = ImageGrab.grab()
full_fn = os.path.join(out_dir, 'verify_full.png')
full.save(full_fn)
print(f'\n全屏截图: {full.size} → verify_full.png')
print('（如果全屏尺寸是 1920x1080 或更大，说明是物理像素，坐标可直接用）')
