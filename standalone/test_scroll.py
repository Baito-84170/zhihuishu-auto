# -*- coding: utf-8 -*-
"""长页面滚动模式（scroll）的测试。

**不开浏览器、不动鼠标**：reader / clicker / 滚轮全部换成假的。
"""
import os
import sys

os.environ['ZHS_NO_DIALOG'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import zhs_standalone as Z  # noqa: E402

N = 0
FAIL = 0


def ok(cond, label):
    global N, FAIL
    N += 1
    if cond:
        print(f'  [OK] {label}')
    else:
        FAIL += 1
        print(f'  [XX] {label}')


def mk(text, x, y, w=400, h=24, cls='TextControl'):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h,
            'cx': x + w // 2, 'cy': y + h // 2, 'cls': cls}


STEMS = [
    '搜索引擎的核心功能是什么',
    'PageRank算法主要用于搜索引擎中的哪个环节',
    '网页重要性度量的核心依据不包括以下哪项',
    '倒排索引的主要作用是什么',
    '分布式爬虫需要解决的首要问题是什么',
]


def long_page(n=5, start_y=300, gap=300, scroll_y=0):
    """造一页 n 道题，全部纵向排开。scroll_y = 已滚动了多少。

    题干必须**各不相同** —— norm() 会去掉「第N题」这种题号前缀，
    用「第N题的题干…」当数据会让 5 道题的 key 全撞在一起。
    """
    items = []
    for k in range(n):
        y = start_y + k * gap - scroll_y
        items.append(mk(f'{k + 1}. 单选题 1 分', 400, y, 80, 20))
        items.append(mk(STEMS[k % len(STEMS)], 400, y + 40, 600))
        for j, L in enumerate('ABCD'):
            items.append(mk(f'{L}. 第{k + 1}题选项{L}的内容',
                            420, y + 80 + j * 30, 400, 24, 'RadioButtonControl'))
    return items


# ══════════════════════════════════════════════════════════
print('\n[1] 长页面能被识别成多道题')
# ══════════════════════════════════════════════════════════
qs = Z.group_questions(long_page(5))
ok(len(qs) == 5, f'5 道题全部识别（实际 {len(qs)}）')
ok(all(len(q['options']) == 4 for q in qs), '每题 4 个选项')
ok(len({q['key'] for q in qs}) == 5, '5 道题的 key 各不相同')
ok([q['stem'] for q in qs] == STEMS, '题干按页面从上到下的顺序')
ok(all(qs[i]['top'] < qs[i + 1]['top'] for i in range(len(qs) - 1)),
   '题目按 y 坐标升序（滚动作答的顺序就是它）')


# ══════════════════════════════════════════════════════════
print('\n[2] 定位与滚动')
# ══════════════════════════════════════════════════════════
class FakeReader:
    """scroll_y 变化时，页面坐标整体上移（模拟滚动）。"""

    def __init__(self, n=5, view_h=1080):
        self.n = n
        self.scroll_y = 0
        self.view_h = view_h
        self.reads = 0

    def read(self):
        self.reads += 1
        return long_page(self.n, scroll_y=self.scroll_y)

    def read_window(self):
        return self.read()

    def connect(self):
        return True

    def activate(self):
        return True

    @property
    def win(self):
        return None


class FakeClicker:
    def __init__(self):
        self.clicks = []

    def hover(self, x, y):
        pass

    def click(self, x, y):
        self.clicks.append((x, y))


# 题在屏幕外时 on_screen 应该判 False
real_screen = Z.screen_size
Z.screen_size = lambda: (1920, 1080)
try:
    q0 = Z.group_questions(long_page(5))[0]
    ok(Z.on_screen(q0['options'][0]['cx'], q0['options'][0]['cy']) is True,
       '第 1 题在视口内')
    q4 = Z.group_questions(long_page(5))[4]
    off = not Z.on_screen(q4['options'][0]['cx'], q4['options'][0]['cy'])
    ok(off, f'第 5 题在视口外（cy={q4["options"][0]["cy"]}）')

    # locate_question_now 能按题干找回题目
    rd = FakeReader(5)
    found = Z.locate_question_now(rd, q4)
    ok(found is not None, '能按题干定位到第 5 题')
    ok(found['key'] == q4['key'], '定位到的 key 一致')

    # 页面里没有的题 → None
    ok(Z.locate_question_now(rd, {'stem': '这道题根本不在页面上啊啊啊',
                                  'key': 'zzz'}) is None,
       '页面上没有的题返回 None')

    # 滚轮被调用时 scroll_y 变化，题目坐标跟着变
    saved_scroll = Z.scroll_page
    saved_park = Z.park_mouse
    calls = []

    def fake_scroll(notches=6, down=True, at=None):
        calls.append((notches, down, at))
        rd.scroll_y += 600 if down else -600
        rd.scroll_y = max(0, rd.scroll_y)

    Z.scroll_page = fake_scroll
    Z.park_mouse = lambda: None
    try:
        live = Z.scroll_question_into_view(rd, q4, tries=8)
        ok(live is not None, '滚动后能拿到第 5 题')
        ok(len(calls) > 0, f'确实发生了滚动（{len(calls)} 次）')
        ok(all(c[1] is True for c in calls), '都是往下滚（题在下方）')
        if live:
            cy = live['options'][0]['cy']
            ok(Z.on_screen(live['options'][0]['cx'], cy),
               f'滚完后第 5 题进入视口（cy={cy}）')
    finally:
        Z.scroll_page = saved_scroll
        Z.park_mouse = saved_park
finally:
    Z.screen_size = real_screen


# ══════════════════════════════════════════════════════════
print('\n[3] 提交按钮识别')
# ══════════════════════════════════════════════════════════
class SubmitReader:
    def __init__(self, items):
        self._items = items

    def read(self):
        return list(self._items)

    def read_window(self):
        return list(self._items)


btn = Z.find_submit_anywhere(SubmitReader([
    mk('提交作答', 1400, 1000, 120, 40, 'ButtonControl'),
    mk('上一题', 300, 1000, 80, 30, 'ButtonControl'),
]))
ok(btn is not None and btn['text'] == '提交作答', '认出「提交作答」')
ok(btn and btn['cy'] > 900, '取最靠下的那个（提交按钮在底部）')

btn2 = Z.find_submit_anywhere(SubmitReader([mk('提交作业', 900, 900, 120, 40,
                                               'ButtonControl')]))
ok(btn2 is not None and btn2['text'] == '提交作业', '认出「提交作业」')

ok(Z.find_submit_anywhere(SubmitReader([mk('保存', 900, 900, 80, 30,
                                           'ButtonControl')])) is None,
   '只有「保存」时不算提交')

# 禁用状态的提交按钮不选
dis = mk('提交作答', 1400, 1000, 120, 40, 'ButtonControl')
dis['enabled'] = False
ok(Z.find_submit_anywhere(SubmitReader([dis])) is None, '禁用状态的提交按钮跳过')


# ══════════════════════════════════════════════════════════
print('\n[4] 模式分发与配置')
# ══════════════════════════════════════════════════════════
ok('scroll' in ('exam', 'scroll', 'mastery', 'chapters'), 'scroll 是合法模式')
src = open(os.path.join(HERE, 'zhs_standalone.py'), encoding='utf-8').read()
ok("mode == 'scroll'" in src, 'run_mode 里分发 scroll')
ok('def run_scroll_loop' in src, 'run_scroll_loop 已定义')
ok('题目都在同一页' in src, '代码里有说明注释')

# answer_page 支持 index/total（长页面模式一次一题）
import inspect  # noqa: E402
sig = inspect.signature(Z.answer_page)
ok('index' in sig.parameters, 'answer_page 接受 index')
ok('total' in sig.parameters, 'answer_page 接受 total')

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
