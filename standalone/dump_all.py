# -*- coding: utf-8 -*-
"""把当前页面所有 UIA 文本节点原样打印出来，用于分析选项的真实结构"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import ScreenReader

reader = ScreenReader('edge')
if not reader.connect():
    print('❌ 连不上')
    sys.exit(1)

print(f'窗口: {(reader.win.Name or "").replace(chr(0x200b), "")[:70]}')
items = reader.read()
print(f'共 {len(items)} 个节点\n')
print(f'{"x":>6} {"y":>6} {"w":>5} {"h":>4}  {"class":<18} text')
print('-' * 100)
for it in sorted(items, key=lambda i: (i['y'], i['x'])):
    t = it['text'].replace('\n', '\\n')
    print(f"{it['x']:>6} {it['y']:>6} {it['w']:>5} {it['h']:>4}  {it['cls']:<18} {t[:70]}")
