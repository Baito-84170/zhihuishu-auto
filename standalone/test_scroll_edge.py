# -*- coding: utf-8 -*-
"""长页面模式的最后几题 + 题干污染。

用户实测截图：16 题做完 14 题，最后两题报「✗ 滚不到这道题」。
根因有两个，都在这里锁住。
"""
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zhs_standalone as Z

N = FAIL = 0


def ok(cond, label):
    global N, FAIL
    N += 1
    print(f'  {"[OK]" if cond else "[XX]"} {label}')
    if not cond:
        FAIL += 1


def mk(t, x, y, w=400, h=24, cls='TextControl'):
    return {'text': t, 'x': x, 'y': y, 'w': w, 'h': h,
            'cx': x + w // 2, 'cy': y + h // 2, 'cls': cls}


# ══════════════════════════════════════════════════════════
print('\n[1] 页面框架文字不能混进题干')
# ══════════════════════════════════════════════════════════
# 完全照用户截图：屏幕最上面是标签页标题 + 面包屑，紧跟着就是题目
chrome_items = [
    mk('任务作答详情-自适应学习系统', 700, 10, 300, 20),
    mk('计算思维与人工智能 / 课程任务 / 第三章问题求解与算法作业', 200, 100, 700, 22),
    mk('递归法的核心思路是？', 400, 439, 300),
]
for k, L in enumerate('ABCD'):
    chrome_items.append(mk(f'{L}. 选项{k}', 420, 480 + k * 30, 500, 24,
                           'RadioButtonControl'))

qs = Z.group_questions(chrome_items)
ok(len(qs) == 1, f'识别出 1 道题（实际 {len(qs)}）')
if qs:
    stem = qs[0]['stem']
    ok('递归法' in stem, f'题干是真题干: {stem!r}')
    ok('任务作答详情' not in stem, '没有混进标签页标题')
    ok('第三章问题求解' not in stem, '没有混进面包屑')
    ok('计算思维与人工智能' not in stem, '没有混进课程路径')
    ok(len(stem) < 40, f'题干长度合理（{len(stem)} 字）')

# 多行题干该拼的还是要拼
multi = [
    mk('下列关于搜索引擎的说法中，', 400, 400, 500),
    mk('正确的是哪一项', 400, 428, 500),
]
for k, L in enumerate('ABCD'):
    multi.append(mk(f'{L}. 选项{k}', 420, 470 + k * 30, 500, 24, 'RadioButtonControl'))
qm = Z.group_questions(multi)
ok(len(qm) == 1 and '搜索引擎' in qm[0]['stem'] and '正确' in qm[0]['stem'],
   f'被拆成两行的题干仍然拼起来: {qm[0]["stem"] if qm else "?"!r}')


# ══════════════════════════════════════════════════════════
print('\n[2] 题目在视口上方很远时，要能往上滚')
# ══════════════════════════════════════════════════════════
_orig_screen = Z.screen_size
_orig_locate = Z.locate_question_now
_orig_scroll = Z.scroll_page
_orig_park = Z.park_mouse
Z.screen_size = lambda: (1920, 1080)
Z.park_mouse = lambda: None
try:
    calls = []
    state = {'top': -600}          # 题目在视口上方 600px

    def fake_locate(reader, q):
        t = state['top']
        opts = [{'letter': L, 'label': f'选项{L}', 'cx': 500, 'cy': t + 60 + i * 30}
                for i, L in enumerate('ABCD')]
        return {'key': q['key'], 'stem': q['stem'], 'type': 'single',
                'options': opts, 'top': t}

    def fake_scroll(notches=6, down=True, at=None):
        calls.append((notches, down))
        # 页面往下滚 → 内容整体上移 → top 变小
        # 页面往上滚 → 内容整体下移 → top 变大
        state['top'] += 60 * notches * (-1 if down else 1)

    Z.locate_question_now = fake_locate
    Z.scroll_page = fake_scroll
    q = {'key': 'k', 'stem': '递归法的核心思路是？', 'top': -600}

    live = Z.scroll_question_into_view(None, q)
    ok(live is not None, '拿到了题目')
    ok(0 <= state['top'] <= 1080, f'最终落在视口内（top={state["top"]}）')
    ok(all(d is False for _n, d in calls), '方向全都是往上滚')
    ok(len(calls) <= 8, f'没有把重试次数耗光（{len(calls)} 次）')
    # 一次要滚得够多，不能每轮只挪一格
    ok(any(n > 3 for n, _d in calls), f'按距离滚了多格: {calls[:3]}')
finally:
    Z.screen_size = _orig_screen
    Z.locate_question_now = _orig_locate
    Z.scroll_page = _orig_scroll
    Z.park_mouse = _orig_park


# ══════════════════════════════════════════════════════════
print('\n[3] 滚到边界后不能死循环')
# ══════════════════════════════════════════════════════════
Z.screen_size = lambda: (1920, 1080)
Z.park_mouse = lambda: None
try:
    stuck_calls = []

    def stuck_locate(reader, q):
        opts = [{'letter': L, 'label': f'选项{L}', 'cx': 500, 'cy': 1400 + i * 30}
                for i, L in enumerate('ABCD')]
        return {'key': q['key'], 'stem': q['stem'], 'type': 'single',
                'options': opts, 'top': 1400}      # 永远在下方，且滚不动

    Z.locate_question_now = stuck_locate
    Z.scroll_page = lambda notches=6, down=True, at=None: stuck_calls.append(1)
    q2 = {'key': 'k2', 'stem': '某道永远滚不到的题', 'top': 1400}
    Z.scroll_question_into_view(None, q2)
    ok(len(stuck_calls) <= 4, f'发现滚不动就提前收手（滚了 {len(stuck_calls)} 次）')
finally:
    Z.screen_size = _orig_screen
    Z.locate_question_now = _orig_locate
    Z.scroll_page = _orig_scroll
    Z.park_mouse = _orig_park


# ══════════════════════════════════════════════════════════
print('\n[4] 题干被污染时，按序号兜底定位')
# ══════════════════════════════════════════════════════════
class FakeReader:
    def __init__(self, items):
        self._items = items

    def read(self):
        return list(self._items)


def page_of(n=5):
    items = []
    for i in range(n):
        y = 300 + i * 300
        items.append(mk(f'第{i + 1}题的题干内容各不相同{i}', 400, y, 600))
        for k, L in enumerate('ABCD'):
            items.append(mk(f'{L}. 选项{i}{k}', 420, y + 40 + k * 30, 400, 24,
                            'RadioButtonControl'))
    return items


items = page_of(5)
known = Z.group_questions(items)
ok(len(known) == 5, f'5 道题（实际 {len(known)}）')

# 模拟：q 的 key 被污染过（对不上页面），但位置还在
bad_q = dict(known[3])
bad_q['key'] = '污染过的键' + 'x' * 20
rd = FakeReader(items)
found = Z.locate_question_by_index(rd, known, bad_q)
ok(found is not None, '按序号找回来了')
ok(found is not None and found['top'] == known[3]['top'], '找的是同一位置那道题')

# 页面完全换了一批题 → 不该乱认
other = page_of(3)
found2 = Z.locate_question_by_index(FakeReader(other), known, bad_q)
ok(found2 is None or abs(found2['top'] - known[3]['top']) < 400,
   '页面换掉时不会硬认一个错的')


# ══════════════════════════════════════════════════════════
print('\n[5] run_scroll_loop 会用序号兜底')
# ══════════════════════════════════════════════════════════
src = open(os.path.join(HERE := os.path.dirname(os.path.abspath(__file__)),
                        'zhs_standalone.py'), encoding='utf-8').read()
ok('def locate_question_by_index' in src, '定义了 locate_question_by_index')
ok('locate_question_by_index(reader, qs, q)' in src, 'run_scroll_loop 里调用了它')
ok('按题干没找到，改用题号定位到了' in src, '有明确日志')
ok('CHROME_TEXT_RE' in src, '定义了框架文字过滤器')
ok('joined < 2' in src, '题干最多拼 2 行')
ok('stuck' in src and '滚不动' in src, '有"滚不动就收手"的判断')

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
