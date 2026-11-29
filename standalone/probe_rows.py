# -*- coding: utf-8 -*-
"""只读诊断：找到作业列表里的每一行，打印行内所有可点控件及坐标。不点击任何东西。"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

import uiautomation as auto

auto.SetGlobalSearchTimeout(2.0)

KW = ('第三章', '第四章', '第五章', '第六章')


def norm(s):
    return (s or '').replace('\u200b', '').replace('\n', '')


def main():
    edge = None
    for w in auto.GetRootControl().GetChildren():
        try:
            if 'Chrome_WidgetWin' in (w.ClassName or '') and 'edge' in norm(w.Name).lower():
                edge = w
                break
        except Exception:
            pass
    if edge is None:
        print('❌ 没找到 Edge')
        return 1

    print(f'Edge: {norm(edge.Name)[:70]}')

    # 找含题干特征的 ListItem
    rows = []
    for ctrl, depth in auto.WalkControl(edge, maxDepth=30):
        if ctrl.ControlTypeName == 'ListItemControl':
            t = norm(ctrl.Name)
            if any(k in t for k in KW):
                rows.append(ctrl)

    print(f'匹配到 {len(rows)} 个作业行\n')
    for i, row in enumerate(rows, 1):
        r = row.BoundingRectangle
        print(f'--- 行{i}: y={r.top}  {norm(row.Name)[:50]}')
        for c in row.GetChildren():
            cr = c.BoundingRectangle
            nm = norm(c.Name)
            if not nm:
                continue
            cx, cy = (cr.left + cr.right) // 2, (cr.top + cr.bottom) // 2
            print(f'    [{c.ControlTypeName:<18}] @({cx},{cy}) rect=({cr.left},{cr.top},{cr.right},{cr.bottom})  "{nm[:28]}"')
    return 0


if __name__ == '__main__':
    sys.exit(main())
