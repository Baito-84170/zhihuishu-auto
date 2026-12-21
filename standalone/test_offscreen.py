# -*- coding: utf-8 -*-
"""长页面模式：坐标在屏幕外时必须先滚动，不能直接退回 UIA。

用户实测：37 题做完 34 题，漏了 3 题。日志里：

    ⚠ 选项 B 的 (415,5490) 点不到（屏幕外），走 UIA
    ⚠ (415,5490) 坐标在屏幕外，改用 UIA 激活「一系列预先编写好的模块和函数」
    ✓ UIA click 成功

UIA 报"成功"了，但答题卡上那题还是白的 —— 因为 UIA 激活对深在页面
下方的元素并不可靠。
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


# ══════════════════════════════════════════════════════════
print('\n[1] 屏幕外坐标触发滚动')
# ══════════════════════════════════════════════════════════
_screen = Z.screen_size
_scroll = Z.scroll_page
_park = Z.park_mouse
_locate_q = Z.locate_question_now
_locate_o = Z.locate_options_now
_click_item = Z.click_item
_dbz = Z.in_dead_zone

Z.screen_size = lambda: (1920, 1080)
Z.park_mouse = lambda: None
Z.in_dead_zone = lambda y: False

state = {'cy': 5490, 'scrolled': 0}


class FakeReader:
    def read(self):
        return []


class FakeClicker:
    pass


def fake_scroll(notches=6, down=True, at=None):
    state['scrolled'] += 1
    state['cy'] += 60 * notches * (-1 if down else 1)


def fake_locate_options(reader, q):
    cy = state['cy']
    return {L: (415, cy + i * 40) for i, L in enumerate('ABCD')}


def fake_locate_q(reader, q):
    cy = state['cy']
    return {'key': q['key'], 'stem': q['stem'], 'type': 'single', 'top': cy,
            'options': [{'letter': L, 'label': f'选项{L}', 'cx': 415,
                         'cy': cy + i * 40} for i, L in enumerate('ABCD')]}


clicked = []


def fake_click(reader, clicker, it, log=None):
    clicked.append((it['cx'], it['cy']))
    return True


Z.scroll_page = fake_scroll
Z.locate_question_now = fake_locate_q
Z.locate_options_now = fake_locate_options
Z.click_item = fake_click

class FakeSolver:
    """固定返回 B，不需要真的题库/AI。"""
    stats = {'bank': 0, 'ai': 0, 'miss': 0, 'unmap': 0}

    def solve(self, q):
        return 'B', 'AI'

    def remember_fingerprint(self, q, ans):
        return False


try:
    q = {'key': 'k', 'type': 'single', 'stem': '在 Python 中，模块是指什么？',
         'top': 5490,
         'options': [{'letter': L, 'label': f'一系列预先编写好的模块和函数{L}',
                      'cx': 415, 'cy': 5490 + i * 40} for i, L in enumerate('ABCD')]}
    logs = []
    n, stopped = Z.answer_page(None, FakeClicker(), FakeSolver(),
                               {'dry_run': False, 'interval_ms': 0,
                                'verify_before_click': True, 'click_offset_x': 0},
                               [q], lambda: False, logs.append)
finally:
    Z.screen_size = _screen
    Z.scroll_page = _scroll
    Z.park_mouse = _park
    Z.locate_question_now = _locate_q
    Z.locate_options_now = _locate_o
    Z.click_item = _click_item
    Z.in_dead_zone = _dbz

ok(state['scrolled'] > 0, f'确实滚动了（{state["scrolled"]} 次）')
ok(any('先滚进来' in l for l in logs), '日志说明了"先滚进来"')
ok(clicked, '发生了点击')
if clicked:
    cy = clicked[0][1]
    ok(0 <= cy <= 1080, f'点击坐标落在视口内（cy={cy}）')
ok(n == 1, f'这题算作答成功（n={n}）')


# ══════════════════════════════════════════════════════════
print('\n[2] 静态检查：不再一发现屏幕外就退回 UIA')
# ══════════════════════════════════════════════════════════
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'zhs_standalone.py'), encoding='utf-8').read()
i = src.index('def answer_page')
j = src.index('def _hover_tile')
body = src[i:j]
ok('scroll_question_into_view(reader, q)' in body,
   'answer_page 里会调用滚动')
ok('先滚进来' in body, '有明确日志')
ok('还是点不到，退回 UIA' in body, '滚动无效时才退回 UIA')
# 旧写法（直接走 UIA，不试滚动）不该再出现
ok('），走 UIA' not in body, '旧的"直接走 UIA"已移除')


# ══════════════════════════════════════════════════════════
print('\n[3] 滚动后坐标过期要重新取')
# ══════════════════════════════════════════════════════════
ok('locate_options_now(reader, q) or {}' in body,
   '滚动后重新定位选项坐标')
ok('滚动后坐标' in body, '日志里能看出新坐标')


print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
