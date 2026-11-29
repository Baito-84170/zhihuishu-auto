"""
验证：Windows UIA 能否从浏览器外部读到页面文本与坐标
不注入页面、不装扩展，纯外部读取。检测不到。
"""
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')

import uiautomation as auto

auto.SetGlobalSearchTimeout(2.0)


def find_browser_windows():
    root = auto.GetRootControl()
    found = []
    for w in root.GetChildren():
        try:
            cls = w.ClassName or ''
            name = w.Name or ''
            if 'Chrome_WidgetWin' in cls or 'MozillaWindowClass' in cls:
                found.append(w)
                print(f'  [{w.ControlTypeName}] cls={cls!r} name={name[:60]!r}')
        except Exception:
            pass
    return found


def dump_texts(ctrl, max_nodes=400, max_depth=40):
    """广度优先收集有名字的控件及其屏幕坐标"""
    out = []
    queue = [(ctrl, 0)]
    while queue and len(out) < max_nodes:
        node, depth = queue.pop(0)
        if depth > max_depth:
            continue
        try:
            name = (node.Name or '').strip()
            if name:
                r = node.BoundingRectangle
                out.append({
                    'text': name,
                    'cls': node.ControlTypeName,
                    'left': r.left, 'top': r.top,
                    'right': r.right, 'bottom': r.bottom,
                    'w': r.width(), 'h': r.height(),
                })
            for c in node.GetChildren():
                queue.append((c, depth + 1))
        except Exception:
            continue
    return out


def main():
    print('=== 1. 查找浏览器窗口 ===')
    wins = find_browser_windows()
    if not wins:
        print('没找到浏览器窗口')
        return

    win = wins[0]
    print(f'\n=== 2. 读取窗口内容 (最多 400 个文本节点) ===')
    t0 = time.time()
    items = dump_texts(win, max_nodes=400)
    elapsed = time.time() - t0
    print(f'读 {len(items)} 个文本节点，耗时 {elapsed:.2f}s\n')

    # 只看有实际内容的（过滤空/纯符号）
    real = [i for i in items if len(i['text']) >= 2]
    print(f'有效文本节点: {len(real)}\n')

    print('=== 3. 前 40 条（文本 + 坐标）===')
    for i in real[:40]:
        print(f"  ({i['left']:5d},{i['top']:5d}) {i['w']:4d}x{i['h']:<3d} [{i['cls']:<18s}] {i['text'][:56]}")

    # 关键验证：能不能读到类似题目/选项的文本
    print('\n=== 4. 题目特征检测 ===')
    import re
    opt_re = re.compile(r'^\s*[A-D]\s*[.、)．:：]')
    opts = [i for i in real if opt_re.match(i['text'])]
    has_qtype = [i for i in real if re.search(r'单选题|多选题|判断题|填空题|题测|总分|题数', i['text'])]
    print(f'选项样式文本 (A./B./C.): {len(opts)} 条')
    for o in opts[:8]:
        print(f"    ({o['left']},{o['top']}) {o['text'][:50]}")
    print(f'题型/考试字样: {len(has_qtype)} 条')
    for q in has_qtype[:6]:
        print(f"    ({q['left']},{q['top']}) {q['text'][:50]}")

    if opts or has_qtype:
        print('\n✅ UIA 能读到页面内容 —— 外部读屏方案可行')
    else:
        print('\n⚠️ 没读到题目特征，可能当前页面不是考试页，或 Chromium UIA 未启用')


if __name__ == '__main__':
    main()
