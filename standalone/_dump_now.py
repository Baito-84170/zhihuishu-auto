# -*- coding: utf-8 -*-
"""只读：把当前前台浏览器页面的 UIA 节点全量打出来。不点击任何东西。"""
import sys
sys.stdout.reconfigure(encoding='utf-8')
import zhs_standalone as z

cfg = z.load_config('config.json')
r = z.ScreenReader(cfg['browser_keyword'])
if not r.connect():
    print('❌ 没连上浏览器')
    raise SystemExit(1)
print('窗口:', (r.win.Name or '').replace('\u200b', '')[:90])
items = r.read()
print(f'节点总数: {len(items)}\n')
print(f'{"cls":<22}{"x":>6}{"y":>7}{"w":>6}{"h":>6}  text')
for it in sorted(items, key=lambda i: (i['y'], i['x'])):
    print(f'{it["cls"]:<22}{it["x"]:>6}{it["y"]:>7}{it["w"]:>6}{it["h"]:>6}  {it["text"][:60]}')
