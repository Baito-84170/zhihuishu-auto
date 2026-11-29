# -*- coding: utf-8 -*-
"""只读诊断：全树找指定文本的控件，打印类型/坐标/是否可点。不点击。"""
import sys
sys.stdout.reconfigure(encoding='utf-8')
import uiautomation as auto

auto.SetGlobalSearchTimeout(2.0)
TARGETS = ('开始答题', '继续答题', '开始考试')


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

    hits = 0
    for ctrl, depth in auto.WalkControl(edge, maxDepth=40):
        try:
            nm = norm(ctrl.Name)
            if not nm:
                continue
            for t in TARGETS:
                if nm == t or nm.startswith(t):
                    r = ctrl.BoundingRectangle
                    cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                    kind = ctrl.ControlTypeName
                    pats = []
                    try:
                        p = ctrl.GetClickablePoint()
                        pats.append(f'clickable=({p.x},{p.y})')
                    except Exception as e:
                        pats.append(f'clickable=ERR({type(e).__name__})')
                    print(f'[{kind:<18}] @({cx},{cy}) rect=({r.left},{r.top},{r.right},{r.bottom}) inv={"Y" if r.isempty==0 else "N"}  "{nm[:20]}"  {" ".join(pats)}')
                    hits += 1
                    break
        except Exception:
            pass
    print(f'\n共 {hits} 个匹配')
    return 0


if __name__ == '__main__':
    sys.exit(main())
