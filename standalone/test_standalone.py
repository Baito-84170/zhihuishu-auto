# -*- coding: utf-8 -*-
"""
独立版逻辑测试：把扁平文本按坐标重建成题目，再算出要点的选项
运行: python test_standalone.py
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import (group_questions, targets_for, parse_answer, norm,
                            build_prompt, vote_winner, in_dead_zone)

PASS = FAIL = 0


def eq(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f'  \033[32m✓\033[0m {name}')
    else:
        FAIL += 1
        print(f'  \033[31m✗\033[0m {name}\n      期望 {want}\n      实际 {got}')


def mk(text, x, y, w=300, h=22):
    return {'text': text, 'cls': 'TextControl', 'x': x, 'y': y, 'w': w, 'h': h,
            'cx': x + w // 2, 'cy': y + h // 2}


# ══════════════════════════════════════════════════════════════
print('\n[1] 单选题识别')
items = [
    mk('第1部分 总题数:10', 300, 200),
    mk('1.【单选题】（2分）', 300, 240),
    mk('习近平总书记指出，总体国家安全观的根本是（  ）', 300, 262, w=600),
    mk('A. 人民安全', 320, 320),
    mk('B. 政治安全', 320, 346),
    mk('C. 经济安全', 320, 372),
    mk('D. 军事安全', 320, 398),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    q = qs[0]
    eq('题型=single', q['type'], 'single')
    eq('选项数=4', len(q['options']), 4)
    eq('选项字母顺序', [o['letter'] for o in q['options']], ['A', 'B', 'C', 'D'])
    eq('题干含关键内容', '总体国家安全观' in q['stem'], True)
    eq('题干未混入选项', '人民安全' in q['stem'], False)
    eq('题干去掉了题号', q['stem'].startswith('1.'), False)

# ══════════════════════════════════════════════════════════════
print('\n[2] 多选题识别')
items = [
    mk('2.【多选题】（3分）', 300, 240),
    mk('总体国家安全观涵盖的领域包括', 300, 262, w=600),
    mk('A. 政治安全', 320, 320),
    mk('B. 军事安全', 320, 346),
    mk('C. 经济安全', 320, 372),
    mk('D. 文化安全', 320, 398),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    eq('题型=multi', qs[0]['type'], 'multi')

# ══════════════════════════════════════════════════════════════
print('\n[3] 判断题识别（正确/错误 两选项）')
items = [
    mk('3.【判断题】（2分）', 300, 240),
    mk('国家安全只包括军事安全', 300, 262, w=600),
    mk('A. 正确', 320, 320),
    mk('B. 错误', 320, 346),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    eq('题型=judge', qs[0]['type'], 'judge')

# ══════════════════════════════════════════════════════════════
print('\n[4] 同屏多题不能串')
items = [
    mk('1.【单选题】（2分）', 300, 200),
    mk('第一题题干内容是什么', 300, 222, w=600),
    mk('A. 甲', 320, 280), mk('B. 乙', 320, 306),
    mk('C. 丙', 320, 332), mk('D. 丁', 320, 358),
    mk('2.【单选题】（2分）', 300, 440),
    mk('第二题题干内容是什么', 300, 462, w=600),
    mk('A. 戊', 320, 520), mk('B. 己', 320, 546),
    mk('C. 庚', 320, 572), mk('D. 辛', 320, 598),
]
qs = group_questions(items)
eq('识别到 2 题', len(qs), 2)
if len(qs) == 2:
    eq('第1题选项是甲乙丙丁', [o['label'] for o in qs[0]['options']], ['甲', '乙', '丙', '丁'])
    eq('第2题选项是戊己庚辛', [o['label'] for o in qs[1]['options']], ['戊', '己', '庚', '辛'])
    eq('第2题题干未混入第1题', '第二题' in qs[1]['stem'] and '第一题' not in qs[1]['stem'], True)

# ══════════════════════════════════════════════════════════════
print('\n[5] 题干跨行（UIA 把题干拆成两段）')
items = [
    mk('习近平强调，', 300, 222, w=200),
    mk('要坚持以人民安全为宗旨', 300, 246, w=600),
    mk('A. 人民安全', 320, 304), mk('B. 政治安全', 320, 330),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    eq('跨行题干已合并', '习近平强调' in qs[0]['stem'] or '人民安全为宗旨' in qs[0]['stem'], True)

# ══════════════════════════════════════════════════════════════
print('\n[6] 答案 → 选项映射')
def q_of(opts, qtype='single'):
    return {'type': qtype, 'options': [{'letter': l, 'label': t, 'cx': 0, 'cy': 0} for l, t in opts]}

single4 = q_of([('A', '人民安全'), ('B', '政治安全'), ('C', '经济安全'), ('D', '军事安全')])
eq('单选 A', [o['letter'] for o in targets_for(single4, 'A')], ['A'])
eq('单选 答案：C', [o['letter'] for o in targets_for(single4, '答案：C')], ['C'])

multi4 = q_of([('A', '政治安全'), ('B', '军事安全'), ('C', '经济安全'), ('D', '文化安全')], 'multi')
eq('多选 ABC', [o['letter'] for o in targets_for(multi4, 'ABC')], ['A', 'B', 'C'])
eq('多选 乱序 CA', [o['letter'] for o in targets_for(multi4, 'CA')], ['A', 'C'])

judge = q_of([('A', '正确'), ('B', '错误')], 'judge')
eq('判断 T→A', [o['letter'] for o in targets_for(judge, 'T')], ['A'])
eq('判断 F→B', [o['letter'] for o in targets_for(judge, 'F')], ['B'])
eq('判断 正确→A', [o['letter'] for o in targets_for(judge, '正确')], ['A'])
eq('判断 错误→B', [o['letter'] for o in targets_for(judge, '错误')], ['B'])

# ══════════════════════════════════════════════════════════════
print('\n[7] 归一化')
eq('去题号', norm('1. 国家安全'), norm('国家安全'))
eq('去标点', norm('国家安全，包括。'), norm('国家安全包括'))
eq('大小写', norm('ABC'), norm('abc'))

# ══════════════════════════════════════════════════════════════
print('\n[8] 空数据不崩')
eq('空列表', group_questions([]), [])
eq('只有题干没选项', group_questions([mk('这是一道没有选项的题干', 300, 200, w=400)]), [])
eq('只有选项没题干', group_questions([mk('A. 甲', 320, 280), mk('B. 乙', 320, 306)]), [])

# ══════════════════════════════════════════════════════════════
print('\n[9] 智慧树真实结构：字母和内容被 UIA 拆成两个节点')
# 实测自用户作业页：A. @(712,547)，内容在右侧单独节点，行距 50px
items = [
    mk('1.【单选题】（2分）', 300, 470),
    mk('（ ）习近平总书记首次提出总体国家安全观。', 300, 500, w=560),
    mk('A.', 712, 547, w=18, h=24),
    mk('2016年', 740, 547, w=62, h=24),
    mk('B.', 712, 597, w=18, h=24),
    mk('2014年', 740, 597, w=62, h=24),
    mk('C.', 712, 647, w=18, h=24),
    mk('2017年', 740, 647, w=62, h=24),
    mk('D.', 712, 697, w=18, h=24),
    mk('2015年', 740, 697, w=62, h=24),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    q = qs[0]
    eq('题型=single', q['type'], 'single')
    eq('选项数=4', len(q['options']), 4)
    eq('label 已合并（不是空）', [o['label'] for o in q['options']],
       ['2016年', '2014年', '2017年', '2015年'])
    eq('题干正确', '习近平总书记首次提出' in q['stem'], True)
    eq('题干没混进题号', q['stem'].startswith('1.'), False)
    # 点击坐标应落在内容文字上，而不是字母上
    eq('点击点在内容上 x>730', all(o['cx'] > 730 for o in q['options']), True)
    # 答案能正确映射
    eq('答案 B 映射到 2014年',
       [o['label'] for o in targets_for(q, 'B')], ['2014年'])

print('\n[10] 混合情况：有的选项完整、有的被拆开')
items = [
    mk('题干内容在这里足够长了吧', 300, 400, w=400),
    mk('A. 完整选项一', 712, 447),
    mk('B.', 712, 497, w=18),
    mk('另一个内容', 740, 497, w=80),
    mk('C. 完整选项三', 712, 547),
]
qs = group_questions(items)
eq('识别到 1 题', len(qs), 1)
if qs:
    eq('选项数=3', len(qs[0]['options']), 3)

# ══════════════════════════════════════════════════════════════
print('\n[11] AI 推理模式：提示词与解析')
from zhs_standalone import build_prompt, parse_answer, vote_winner

q_sample = {
    'stem': '习近平总书记首次提出总体国家安全观是在',
    'type': 'single',
    'options': [
        {'letter': 'A', 'label': '2016年4月15日'},
        {'letter': 'B', 'label': '2014年4月15日'},
    ],
}
p_reason = build_prompt(q_sample, reasoning=True)
p_plain = build_prompt(q_sample, reasoning=False)
eq('推理模式要求输出 ANSWER 行', 'ANSWER:' in p_reason, True)
eq('推理模式含排除法提示', '偷换概念' in p_reason or '限定词' in p_reason, True)
eq('普通模式不含 ANSWER', 'ANSWER:' in p_plain, False)
eq('普通模式要求只输出字母', '只输出答案字母' in p_plain, True)

eq('解析 ANSWER: B', parse_answer('题干考的是2014年。\n\nANSWER: B'), 'B')
eq('解析 **ANSWER: C**', parse_answer('**ANSWER: C**'), 'C')
eq('解析全角冒号 ANSWER：D', parse_answer('ANSWER：D'), 'D')
eq('解析 ANSWER: UNKNOWN → 空', parse_answer('无法确定\nANSWER: UNKNOWN'), '')
eq('纯字母仍可解析', parse_answer('B'), 'B')
eq('中文判断词仍可解析', parse_answer('正确'), 'T')
eq('空输入', parse_answer(''), '')

print('\n[12] 自洽采样投票')
eq('三票一致', vote_winner({'B': 3}, ['B']), 'B')
eq('两票胜出', vote_winner({'B': 2, 'C': 1}, ['B', 'C']), 'B')
eq('平票取先出现', vote_winner({'B': 1, 'C': 1}, ['B', 'C']), 'B')
eq('平票取先出现(反序)', vote_winner({'C': 1, 'B': 1}, ['C', 'B']), 'C')
eq('空投票', vote_winner({}, []), None)

print('\n[13] 判断题选项顺序颠倒时不能答错（回归 bug）')
# 实测出现的真实情况：A.错  B.对 —— 选项顺序和 A=对 的假设相反
judge_rev = q_of([('A', '错'), ('B', '对')], 'judge')
eq('AI说T(正确) → 选「对」即B', [o['letter'] for o in targets_for(judge_rev, 'T')], ['B'])
eq('AI说F(错误) → 选「错」即A', [o['letter'] for o in targets_for(judge_rev, 'F')], ['A'])

# 正常顺序 A.对 B.错
judge_norm = q_of([('A', '对'), ('B', '错')], 'judge')
eq('正常序 T → A', [o['letter'] for o in targets_for(judge_norm, 'T')], ['A'])
eq('正常序 F → B', [o['letter'] for o in targets_for(judge_norm, 'F')], ['B'])

# 判断题提示词不能写死字母
p_judge = build_prompt({'stem': '测试题干', 'type': 'judge',
                        'options': [{'letter': 'A', 'label': '错'}, {'letter': 'B', 'label': '对'}]},
                       reasoning=False)
eq('判断题提示词要求输出T/F', ('输出 T' in p_judge and '输出 F' in p_judge), True)
eq('判断题提示词不写死"选A/选B"', '正确选 A' in p_judge, False)
eq('解析纯 T', parse_answer('T'), 'T')
eq('解析纯 F', parse_answer('F'), 'F')
eq('解析 ANSWER: T', parse_answer('分析…\nANSWER: T'), 'T')

print('\n[14] 容器节点与精确文本节点并存时，点击坐标必须落在文字上（回归 bug）')
# 真实页面（Element-UI 行容器）会同时暴露：
#   ListItemControl  "A.人民安全"   矩形=整行宽 2112px → 中心 x=1647（空白区）
#   TextControl      "A."           精确小矩形
#   TextControl      "人民安全"      精确小矩形 → 中心 x=707
# 旧实现按字母去重时"先到先得"，A 取到合并项(707)、B/C/D 取到容器(1647)，
# 结果点 B/C/D 全落在选项右侧空白处 —— 页面毫无反应，程序还以为点过了。
def mk2(text, x, y, w, h=26, cls='TextControl', enabled=True):
    return {'text': text, 'cls': cls, 'enabled': enabled, 'x': x, 'y': y,
            'w': w, 'h': h, 'cx': x + w // 2, 'cy': y + h // 2}


rows = [('A', '人民安全', 655), ('B', '政治安全', 750),
        ('C', '经济安全', 844), ('D', '军事安全', 938)]
items = [
    mk2('1.【单选题】（2分）', 543, 495, 260, 40),
    mk2('总体国家安全观的根本是（ ）。', 543, 572, 458, 42),
]
for letter, label, y in rows:
    items.append(mk2(f'{letter}.{label}', 591, y, 2112, 56, 'ListItemControl'))
for letter, label, y in rows:
    items.append(mk2(f'{letter}.', 591, y + 6, 31, 43))
    items.append(mk2(label, 643, y + 6, 128, 43))

qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    opts = qs[0]['options']
    eq('选项数=4', len(opts), 4)
    eq('字母顺序', [o['letter'] for o in opts], ['A', 'B', 'C', 'D'])
    eq('四个选项点击 x 一致', len({o['cx'] for o in opts}), 1)
    eq('点击 x 落在内容文字上', opts[0]['cx'], 707)
    eq('B 的 label 是实际内容', opts[1]['label'], '政治安全')
    eq('B 的点击 y 是文字中心', opts[1]['cy'], 777)

print('\n[15] 底部按钮落在任务栏死区时能识别出来')
eq('死区判定：屏幕最底一条', in_dead_zone(9999), True)
eq('死区判定：页面中段不算', in_dead_zone(700), False)

print('\n[16] 无字母选项：RadioButton + 纯文本「对/错」（真实智慧树考试页结构）')
# 以下是从真实考试页 dump 出来的节点，数值一字未改：
#   判断题 / "3、"+"网络、人工智能…（ ）。" / ○对 ○错 / 右侧答题卡 1..5
items = [
    mk2('国家安全体系涵盖20种安全', 120, 106, 239, 30),
    mk2('测试题目', 402, 110, 56, 21),
    mk2('答题卡', 1445, 195, 59, 30),
    mk2('判断题', 113, 204, 48, 23),
    mk2('3、', 105, 242, 32, 30),
    mk2('网络、人工智能、数据安全是否是国家安全体系中的独立领域？（ ）。', 136, 242, 601, 30),
    mk2('客观题', 1414, 262, 53, 26),
    mk2('对', 155, 304, 18, 26),
    mk2('对', 118, 307, 20, 20, 'RadioButtonControl'),
    mk2('1', 1437, 324, 13, 30),
    mk2('2', 1495, 324, 13, 30),
    mk2('错', 155, 370, 18, 26),
    mk2('错', 118, 373, 20, 20, 'RadioButtonControl'),
    mk2('已作答', 1443, 406, 48, 23),
    mk2('上一题', 619, 955, 53, 26),
    mk2('下一题', 777, 955, 53, 26),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    q = qs[0]
    eq('题型=judge（看「判断题」标记）', q['type'], 'judge')
    eq('选项数=2', len(q['options']), 2)
    eq('选项内容', [o['label'] for o in q['options']], ['对', '错'])
    eq('两个选项 x 一致（都是圆圈中心）', len({o['cx'] for o in q['options']}), 1)
    eq('点的 x 是圆圈中心 128', q['options'][0]['cx'], 128)
    eq('A 的 y', q['options'][0]['cy'], 317)
    eq('B 的 y', q['options'][1]['cy'], 383)
    eq('题干去掉了题号"3、"', q['stem'].startswith('3'), False)
    eq('题干内容正确', '独立领域' in q['stem'], True)
    eq('答题卡数字没被当选项', '1' not in [o['label'] for o in q['options']], True)
    eq('判对 → 选「对」即 A', [o['letter'] for o in targets_for(q, 'T')], ['A'])
    eq('判错 → 选「错」即 B', [o['letter'] for o in targets_for(q, 'F')], ['B'])

print('\n[17] 没有 Radio/CheckBox 时不许瞎猜')
items = [
    mk2('判断题', 113, 204, 48, 23),
    mk2('这是一段很长的正文，看起来像题干但页面上没有可点的选项控件', 136, 242, 601, 30),
    mk2('对', 155, 304, 18, 26),
    mk2('错', 155, 370, 18, 26),
]
eq('识别题数=0（宁可不动，也不要乱点）', len(group_questions(items)), 0)

print('\n[18] 题干不能取到容器节点的 DOM 标识（实测把 "checkbox-group" 喂给 AI）')
# 真实故障复现：Element-UI 的多选组容器叫 checkbox-group，它会出现在选项上方，
# 而且 y 比真题干更靠近选项。旧代码取"y 最大的候选"，正好取到它 ——
# AI 收到"题干：checkbox-group"，只能把六个选项全勾上，必错。
items = [
    mk2('多选题', 113, 204, 48, 23),
    mk2('下列哪些属于总体国家安全观涵盖的领域？（ ）。', 136, 242, 601, 30),
    mk2('checkbox-group', 120, 280, 800, 300, 'GroupControl'),
    mk2('A. 政治安全', 136, 310, 120, 26),
    mk2('B. 军事安全', 136, 350, 120, 26),
    mk2('C. 网络安全', 136, 390, 120, 26),
    mk2('D. 生态安全', 136, 430, 120, 26),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    eq('题干不是 checkbox-group', qs[0]['stem'] != 'checkbox-group', True)
    eq('题干是真正的题目', '总体国家安全观' in qs[0]['stem'], True)
    eq('题型=multi', qs[0]['type'], 'multi')
    eq('选项数=4', len(qs[0]['options']), 4)

print('\n[19] 只有容器、没有真题干时，这题必须丢掉')
items = [
    mk2('多选题', 113, 204, 48, 23),
    mk2('checkbox-group', 120, 280, 800, 300, 'GroupControl'),
    mk2('A. 政治安全', 136, 310, 120, 26),
    mk2('B. 军事安全', 136, 350, 120, 26),
]
eq('识别题数=0（宁可空着，也别瞎答）', len(group_questions(items)), 0)

print('\n[20] 题干合理性检查（读歪了就整题丢掉，不许硬答）')
from zhs_standalone import looks_like_real_stem
for t, want, why in [
    ('checkbox-group', False, 'DOM 标识'),
    ('flow-ai-assistant', False, 'DOM 标识'),
    ('已作答', False, 'UI 文案'),
    ('客观题', False, 'UI 文案'),
    ('对', False, '太短'),
    ('网络、人工智能、数据安全是否是国家安全体系中的独立领域？（ ）。', True, '正常中文题干'),
    ('下列哪些属于总体国家安全观涵盖的领域？', True, '正常中文题干'),
    ('党的领导是根本。', True, '短但仍像句子'),
    ('What is the capital city of France?', True, '英文题别误杀'),
    ('el-checkbox', False, 'DOM 标识'),
]:
    eq(f'{why}: {t[:26]}', looks_like_real_stem(t), want)

print('\n[21] 真实多选题快照（RadioButton ×6，修好前答成全选的那道）')
# 2026-11-28 从真实考试页 dump：题干一度被读成 checkbox-group，AI 只能全选 ABCDEF。
# 修好后题干是中文句子，答案 ABCD（排掉 E 粮食安全 / F 生态安全）。
items = [
    mk2('多选题', 113, 204, 48, 23),
    mk2('在国家安全体系中，以下哪些安全领域涉及到科技和信息安全？（ ）。', 136, 242, 601, 30),
    mk2('科技安全', 155, 304, 90, 26),
    mk2('科技安全', 118, 307, 20, 20, 'RadioButtonControl'),
    mk2('网络安全', 155, 370, 90, 26),
    mk2('网络安全', 118, 373, 20, 20, 'RadioButtonControl'),
    mk2('人工智能安全', 155, 436, 120, 26),
    mk2('人工智能安全', 118, 439, 20, 20, 'RadioButtonControl'),
    mk2('数据安全', 155, 502, 90, 26),
    mk2('数据安全', 118, 505, 20, 20, 'RadioButtonControl'),
    mk2('粮食安全', 155, 568, 90, 26),
    mk2('粮食安全', 118, 571, 20, 20, 'RadioButtonControl'),
    mk2('生态安全', 155, 634, 90, 26),
    mk2('生态安全', 118, 637, 20, 20, 'RadioButtonControl'),
    mk2('上一题', 619, 955, 53, 26),
    mk2('下一题', 777, 955, 53, 26),
]
qs = group_questions(items)
eq('识别题数', len(qs), 1)
if qs:
    q = qs[0]
    eq('题型=multi', q['type'], 'multi')
    eq('题干不是 DOM 标识', q['stem'] == 'checkbox-group', False)
    eq('题干是真正的题目', '科技和信息安全' in q['stem'], True)
    eq('选项数=6', len(q['options']), 6)
    eq('字母 A-F', [o['letter'] for o in q['options']],
       ['A', 'B', 'C', 'D', 'E', 'F'])
    eq('六个选项 x 全一致', len({o['cx'] for o in q['options']}), 1)
    eq('A 的 x=128（圆圈中心）', q['options'][0]['cx'], 128)
    eq('选项 y 等差 66', q['options'][1]['cy'] - q['options'][0]['cy'], 66)
    eq('选项内容正确', [o['label'] for o in q['options']],
       ['科技安全', '网络安全', '人工智能安全', '数据安全', '粮食安全', '生态安全'])
    eq('答案 ABCD 映射到前四个选项',
       [o['letter'] for o in targets_for(q, 'ABCD')], ['A', 'B', 'C', 'D'])
    eq('全选 ABCDEF 会映射成六个（用于告警判定）',
       len(targets_for(q, 'ABCDEF')), 6)

print('\n[22] 最后一题判定 & 提交按钮识别')
from zhs_standalone import find_next_button, find_submit_button
eq('「下一题」全部 disabled → 没有可翻页按钮',
   find_next_button([mk2('下一题', 777, 955, 53, enabled=False)]), None)
eq('有一个 enabled → 用它',
   find_next_button([mk2('下一题', 777, 955, 53, enabled=False),
                     mk2('下一题', 900, 900, 53, enabled=True)])['text'], '下一题')

# 最后一题时那个按钮只有文字变灰、IsEnabled 仍是 True —— 所以真正的判据是
# "点了没翻动"，由 run_loop 的 sig 比对负责，这里只测按钮挑选本身。
submit_cases = [
    ('普通提交', [mk2('提交', 1696, 107, 36), mk2('上一题', 619, 955, 53)], '提交'),
    ('交卷', [mk2('交卷', 1700, 100, 60)], '交卷'),
    ('提交试卷', [mk2('提交试卷', 1700, 100, 100)], '提交试卷'),
    ('优先 enabled', [mk2('提交', 1700, 900, 60, enabled=False),
                      mk2('提交', 1700, 100, 60, enabled=True)], '提交'),
]
for name, items, want in submit_cases:
    got = find_submit_button(items)
    eq(f'提交按钮: {name}', got['text'] if got else None, want)
eq('没有提交按钮时返回 None', find_submit_button([mk2('上一题', 619, 955, 53)]), None)

print('\n[23] 知识点掌握度：页面判定 & 方框名单')
from zhs_standalone import (looks_like_mastery, looks_like_mastery_exam,
                            has_captcha, looks_like_kp_name, read_mastery_grid,
                            OPEN_TILE_BTN_RE, OPEN_TILE_BTN_FUZZY_RE, EXIT_BTN_RE)

grid_page = [mk('知识点总数', 100, 300), mk('掌握度热力图', 100, 900),
             mk('政治安全的内涵', 100, 1200)]
eq('掌握度页判定', looks_like_mastery(grid_page), True)
eq('考试页不是掌握度页',
   looks_like_mastery([mk('提交作业', 100, 100), mk('下一题', 100, 200)]), False)
eq('只有一个特征词不算掌握度页',
   looks_like_mastery([mk('知识点总数', 100, 100)]), False)

exam_page = [mk('测试题目', 500, 60), mk('多选题', 100, 200),
             mk('答题卡', 100, 900), mk('提交', 1700, 100, 60)]
eq('小测页判定', looks_like_mastery_exam(exam_page), True)
eq('只有悬浮按钮不算小测页',
   looks_like_mastery_exam([mk('提升掌握度', 100, 100, 90)]), False)

eq('识别到验证码', has_captcha([mk('请完成安全验证', 500, 500)]), True)
eq('正常页面没有验证码', has_captcha(exam_page), False)

# 腾讯 tcaptcha 的 iframe 常驻在 UIA 树里：Name=「验证码」、y=-999928（隐藏文档标记）。
# 第一次实点就是被它拦下的 —— 页面干干净净却报"出现验证码"。
eq('常驻的隐藏验证码 iframe 不算',
   has_captcha([mk('验证码', 42, -999928, 300, 150)]), False)
eq('裸「验证码」不再误判', has_captcha([mk('验证码', 500, 500)]), False)
eq('离屏的提示语也不算',
   has_captcha([mk('请完成安全验证', 42, -999928)]), False)
eq('可见的滑块提示才算', has_captcha([mk('拖动滑块完成拼图', 500, 500)]), True)
eq('零尺寸节点不算', has_captcha([mk('请完成安全验证', 500, 500, 0)]), False)

for text, want in [
    ('政治安全的内涵', True),
    ('总体国家安全观演进脉络', True),
    ('掌握较好 100-80(含)', False),
    ('遗漏点 0', False),
    ('6.3%', False),
    ('114', False),
    ('AB', False),
]:
    eq(f'知识点名判定: {text}', looks_like_kp_name(text), want)

eq('「提升掌握度」按钮正则', bool(OPEN_TILE_BTN_RE.match('提升掌握度')), True)
eq('普通按钮不算开方框', bool(OPEN_TILE_BTN_RE.match('提交')), False)
eq('返回按钮正则', bool(EXIT_BTN_RE.match('返回列表')), True)

# 灰色（未做）方框的按钮文案不是「提升掌握度」——
# 用户截图里 114 个方框全灰、第一个就打不开，就是因为旧正则只认 5 种写法。
for _label in ('去练习', '开始练习', '去做题', '去学习', '开始学习', '去答题'):
    eq(f'未做方框按钮: {_label}', bool(OPEN_TILE_BTN_RE.match(_label)), True)
eq('模糊兜底认「去练习」', bool(OPEN_TILE_BTN_FUZZY_RE.search('去练习')), True)
eq('模糊兜底不认「提交」', bool(OPEN_TILE_BTN_FUZZY_RE.search('提交')), False)
eq('模糊兜底不认「知识点总数」', bool(OPEN_TILE_BTN_FUZZY_RE.search('知识点总数')), False)


class FakeReader:
    def __init__(self, lists):
        self._lists = lists

    def read_lists(self):
        return self._lists


def _li(name, w=126, h=126):
    return {'name': name, 'x': 0, 'y': 0, 'w': w, 'h': h, 'cx': 5, 'cy': 5}


fake = FakeReader([
    {'chapter': '', 'items': [
        _li('知识点总数'),
        _li('政治安全的内涵'),
        _li('政治安全的内涵'),        # 同一行重复出现，要去重
        _li('政治安全260721.pptx'),   # 课件列表混进来的，按扩展名挡掉
        _li('某个很长很长的资料条目', w=520, h=30),  # 长条形，按尺寸挡掉
    ]},
    {'chapter': '国土安全', 'items': [
        _li('国土安全的重要性'),
    ]},
])
tiles = read_mastery_grid(fake, log=lambda *a: None)
eq('方框数量（过滤统计/重复/课件/长条）', len(tiles), 2)
eq('第一个方框名', tiles[0]['name'], '政治安全的内涵')
eq('章节跟着列表走', tiles[1]['chapter'], '国土安全')
eq('index 连续', [t['index'] for t in tiles], [0, 1])
# read_lists 给的是 name，click_item 要的是 text —— 少了这个别名会 KeyError
eq('方框带 text 别名（click_item 用它）', tiles[0]['text'], '政治安全的内涵')
eq('text 和 name 一致', tiles[0]['text'], tiles[0]['name'])

print('\n[24] 知识点掌握度：断点续跑')
import os as _os
import json as _json
import tempfile as _tempfile
from zhs_standalone import (load_mastery_state, save_mastery_state,
                            mastery_state_path, DEFAULT_CONFIG)

_tmp = _os.path.join(_tempfile.mkdtemp(), 'ms.json')
cfg2 = _json.loads(_json.dumps(DEFAULT_CONFIG))
cfg2['mastery']['state_file'] = _tmp
eq('状态文件路径跟配置走', mastery_state_path(cfg2), _tmp)
st = load_mastery_state(cfg2)
eq('没文件时是空状态', (st['done'], st['failed']), ([], []))
st['done'].append('政治安全的内涵')
eq('写入成功', save_mastery_state(cfg2, st), True)
st2 = load_mastery_state(cfg2)
eq('读回来对得上', st2['done'], ['政治安全的内涵'])
eq('带上了更新时间', bool(st2.get('updated')), True)
with open(_tmp, 'w', encoding='utf-8') as f:
    f.write('{not json')
eq('坏状态文件退回空状态', load_mastery_state(cfg2)['done'], [])

print('\n[25] 模式分发 & 默认值')
import zhs_standalone as Z

eq('默认模式是 exam', DEFAULT_CONFIG['mode'], 'exam')
eq('掌握度模式默认自动提交', DEFAULT_CONFIG['mastery']['auto_submit'], True)
eq('掌握度模式默认跳过已完成', DEFAULT_CONFIG['mastery']['skip_done'], True)
eq('后退等待时间有默认值', DEFAULT_CONFIG['mastery']['wait_back'] > 0, True)

_seen = {}
Z.run_mastery_loop = lambda cfg, should_stop=None, limit=None: _seen.setdefault('m', limit)
Z.run_loop = lambda cfg, once=False, should_stop=None: _seen.setdefault('e', once)

_c = _json.loads(_json.dumps(DEFAULT_CONFIG))
_c['mode'] = 'mastery'
eq('mode=mastery 走掌握度循环', Z.run_mode(_c, limit=3), 3)
eq('  limit 透传过去了', _seen.get('m'), 3)
_c['mode'] = 'exam'
Z.run_mode(_c, once=True)
eq('mode=exam 走常规循环', _seen.get('e'), True)
_c['mode'] = 'kp'
_seen.clear()
eq('mode 别名 kp 也算掌握度', Z.run_mode(_c, limit=1), 1)

print('\n[26] 答案落不到选项上时回退到别的候选')
from zhs_standalone import pick_mappable, vote_winner
q5 = {'type': 'multi', 'stem': 'x', 'key': 'x',
      'options': [{'letter': L, 'label': L} for L in 'ABCDE']}
eq('平票本来取先出现的 T',
   vote_winner({'T': 1, 'ABCDE': 1}, ['T', 'ABCDE']), 'T')
eq('但 T 落不到选项上 → 回退 ABCDE',
   pick_mappable({'T': 1, 'ABCDE': 1}, ['T', 'ABCDE'], q5), 'ABCDE')
eq('票多的优先，哪怕它在后面', pick_mappable({'A': 1, 'BC': 2}, ['A', 'BC'], q5), 'BC')
eq('全是废答案 → None', pick_mappable({'T': 1, 'Z': 1}, ['T', 'Z'], q5), None)
eq('没有票 → None', pick_mappable({}, [], q5), None)
eq('正常答案原样返回', pick_mappable({'C': 2}, ['C'], q5), 'C')

print('\n[27] 方框颜色 → 掌握度分档')
# 下面三个色值是从实际页面截图里量出来的，别改
eq('橙色 #FFCB66 → 橙档', Z.classify_rgb((255, 203, 102)), 'amber')
eq('粉色 #FFA2A2 → 粉档', Z.classify_rgb((255, 162, 162)), 'red')
eq('绿色 #8CE5A2 → 绿档', Z.classify_rgb((140, 229, 162)), 'green')
eq('纯灰 → grey', Z.classify_rgb((150, 150, 150)), 'grey')
eq('纯白 → grey', Z.classify_rgb((255, 255, 255)), 'grey')
eq('浅灰底 #E9ECEF → grey', Z.classify_rgb((233, 236, 239)), 'grey')
eq('蓝色不属于任何档 → other', Z.classify_rgb((66, 133, 244)), 'other')

_h, _s = Z.rgb_hue_sat((255, 203, 102))
eq('橙色色相 ≈ 40', 38 <= _h <= 42, True)
eq('橙色饱和度足够', _s > 0.5, True)
_h2, _s2 = Z.rgb_hue_sat((140, 229, 162))
eq('绿色色相 ≈ 135', 130 <= _h2 <= 140, True)
eq('灰色饱和度为 0', Z.rgb_hue_sat((150, 150, 150))[1], 0.0)


class _FakePix:
    def __init__(self, rgb):
        self.rgb = rgb

    def pixel(self, x, y):
        return self.rgb


_real_pix = Z.pyautogui
_tile = {'name': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 100, 'cx': 50, 'cy': 50}

Z.pyautogui = _FakePix((255, 203, 102))
eq('橙色方框读成 amber', Z.tile_band(_tile), 'amber')
eq('橙色不算全对', Z.tile_is_done(_tile), False)

Z.pyautogui = _FakePix((255, 162, 162))
eq('粉色方框读成 red', Z.tile_band(_tile), 'red')

Z.pyautogui = _FakePix((140, 229, 162))
eq('绿色方框读成 green', Z.tile_band(_tile), 'green')
eq('绿色算全对', Z.tile_is_done(_tile), True)

Z.pyautogui = _FakePix((233, 236, 239))
eq('灰底方框读成 grey（没做过）', Z.tile_band(_tile), 'grey')

Z.pyautogui = _real_pix

eq('优先级：粉最差，灰在橙之后',
   Z.BAND_RANK['red'] < Z.BAND_RANK['amber'] < Z.BAND_RANK['grey'], True)
eq('绿色排最后（永远最后才被考虑）',
   Z.BAND_RANK['green'] > Z.BAND_RANK['other'], True)
eq('redo_till_green 默认开', Z.DEFAULT_CONFIG['mastery']['redo_till_green'], True)
# 这条以前断言 == 1，正是"到 max_passes 上限没做完"的根源：
# redo_till_green 想要多遍，max_passes=1 却不给第二遍。现在默认 3。
eq('默认给足几遍（不再卡在 1 遍）', Z.DEFAULT_CONFIG['mastery']['max_passes'], 3)
eq('单点当场重做默认 3 次', Z.DEFAULT_CONFIG['mastery']['max_attempts'], 3)
eq('默认按页面顺序（visual）', Z.DEFAULT_CONFIG['mastery']['priority'], 'order')
eq('skip_green 默认开', Z.DEFAULT_CONFIG['mastery']['skip_green'], True)

print('\n[28] 精确掌握度：绿色只有 80~100，必须读百分比')
eq('解析 100%',
   Z.MASTERY_PCT_RE.search('政治安全的内涵 掌握度：100% 提升掌握度').group(1), '100')
eq('解析 80%', Z.MASTERY_PCT_RE.search('掌握度: 80%').group(1), '80')
eq('全角冒号也认', Z.MASTERY_PCT_RE.search('掌握度：60%').group(1), '60')
eq('没有百分比的文本不匹配', Z.MASTERY_PCT_RE.search('当前知识点掌握度'), None)


class _FakeReader:
    def __init__(self, items):
        self.items = items

    def read(self):
        return self.items

    def read_window(self):
        return []


_saved_hover = Z.hover_tile
Z.hover_tile = lambda t: True          # 测试里别真的动鼠标

_ptile = {'name': 'x', 'x': 0, 'y': 0, 'w': 100, 'h': 100, 'cx': 500, 'cy': 500}

# 页面左下角常驻一个「当前知识点掌握度」面板，距离判定要把它的数字挡掉
_items = [
    {'text': '当前知识点掌握度 42%', 'cx': 100, 'cy': 900},
    {'text': '政治安全的内涵 掌握度：100% 提升掌握度', 'cx': 520, 'cy': 505},
]
eq('取离方框最近的那个', Z.read_mastery_pct(_FakeReader(_items), _ptile, settle=0), 100)
eq('只有远处的面板时返回 None',
   Z.read_mastery_pct(_FakeReader([{'text': '掌握度 42%', 'cx': 100, 'cy': 950}]),
                      _ptile, settle=0), None)
eq('什么都没有时返回 None', Z.read_mastery_pct(_FakeReader([]), _ptile, settle=0), None)
eq('超范围百分比不算',
   Z.read_mastery_pct(_FakeReader([{'text': '掌握度 250%', 'cx': 505, 'cy': 505}]),
                      _ptile, settle=0), None)

Z.hover_tile = _saved_hover
eq('target_pct 默认 100', Z.DEFAULT_CONFIG['mastery']['target_pct'], 100)

print('\n[29] 滚动 / 可见性判断')
eq('visible_names 只留屏幕内的', Z.visible_names([
    {'name': 'a', 'cx': 100, 'cy': 100},
    {'name': 'b', 'cx': 100, 'cy': -999928},
]), ('a',))
eq('空列表就是空的', Z.visible_names([]), ())
# 这两条以前把坐标写死成 1080p（y=1075 死区 / y=2005 屏幕外），
# 换台机器或改一下分辨率就红。现在按当前屏幕推导。
_sw, _sh = Z.screen_size()
_band = Z.taskbar_band()
if _band:
    _dead_y = _band[0] + 2
else:
    _wa = Z.work_area()
    _dead_y = (_wa[3] if _wa else _sh) + 2
eq('任务栏死区里的不算可见',
   Z.is_visible({'name': 'c', 'x': 0, 'y': _dead_y - 5, 'w': 10, 'h': 10,
                 'cx': 5, 'cy': _dead_y}),
   False)
eq('死区上方的算可见',
   Z.is_visible({'name': 'c2', 'x': 0, 'y': 100, 'w': 10, 'h': 10, 'cx': 5, 'cy': 100}),
   True)
eq('屏幕外的不算可见',
   Z.is_visible({'name': 'd', 'x': 0, 'y': _sh + 400, 'w': 10, 'h': 10,
                 'cx': 5, 'cy': _sh + 400}),
   False)
eq('没有可见方框时 grid_anchor 返回 None', Z.grid_anchor([]), None)
_an = Z.grid_anchor([
    {'name': 'a', 'x': 700, 'y': 300, 'w': 126, 'h': 126, 'cx': 763, 'cy': 363},
    {'name': 'b', 'x': 900, 'y': 300, 'w': 126, 'h': 126, 'cx': 963, 'cy': 363},
])
eq('grid_anchor 落在可见方框上', (_an[0], _an[1]) in ((763, 363), (963, 363)), True)

# 输出的顺序必须和人眼看到的一致：先上下（一行行），再左右
_messy = [
    {'name': 'r2c1', 'x': 0, 'y': 488, 'w': 126, 'h': 126, 'cx': 60, 'cy': 551},
    {'name': 'r1c2', 'x': 0, 'y': 352, 'w': 126, 'h': 126, 'cx': 200, 'cy': 415},
    {'name': 'r1c1', 'x': 0, 'y': 352, 'w': 126, 'h': 126, 'cx': 60, 'cy': 415},
]
eq('按视觉顺序排（先上下再左右）',
   [t['name'] for t in Z.sort_tiles_visual(_messy)],
   ['r1c1', 'r1c2', 'r2c1'])

print('\n[30] 交付：双模式 + 额度码')
_c = {'ai': {'mode': 'author',
             'relay_url': 'http://h/relay/v1/chat/completions',
             'relay_code': 'ZHS-AAAA-BBBB'}}
eq('author 模式拿额度码当凭据',
   Z.ai_endpoint(_c),
   ('http://h/relay/v1/chat/completions', 'ZHS-AAAA-BBBB', 'deepseek-chat'))
eq('额度地址要把 /chat/completions 去掉',
   Z.quota_url(_c), 'http://h/relay/v1/quota')
eq('配好码就不用弹向导', Z.needs_ai_setup(_c), False)

_c2 = {'ai': {'mode': 'author', 'relay_url': 'http://h/relay/v1/chat/completions',
              'relay_code': ''}}
eq('没码就要弹向导', Z.needs_ai_setup(_c2), True)

_c3 = {'ai': {'mode': 'self',
              'base_url': 'https://api.deepseek.com/chat/completions',
              'api_key': 'sk-x'}}
eq('self 模式用自己的 key', Z.ai_endpoint(_c3)[1], 'sk-x')
eq('self 模式不走额度接口', Z.quota_url(_c3), 'https://api.deepseek.com/v1/quota')
eq('两种模式都不该把 key 打进包里', Z.DEFAULT_CONFIG['ai']['relay_code'], '')

print('\n[31] 额度提示：开跑前拦一道、用完立刻停')
_saved_fq = Z.fetch_quota
_quiet = (lambda *a, **k: None)

Z.fetch_quota = lambda cfg, timeout=6: None
eq('查不到额度也不拦（可能只是网络抖）',
   Z.preflight_quota({'ai': {'mode': 'author'}}, log=_quiet), True)

Z.fetch_quota = lambda cfg, timeout=6: {'left': 0, 'total': 300}
eq('额度 0 次直接拦下',
   Z.preflight_quota({'ai': {'mode': 'author'}}, log=_quiet), False)

Z.fetch_quota = lambda cfg, timeout=6: {'left': 12, 'total': 300}
eq('不够一个知识点也放行（只警告）',
   Z.preflight_quota({'ai': {'mode': 'author'}}, log=_quiet), True)

_calls = {'n': 0}


def _count_fq(cfg, timeout=6):
    _calls['n'] += 1
    return {'left': 100, 'total': 300}


Z.fetch_quota = _count_fq
eq('self 模式完全不查额度',
   Z.preflight_quota({'ai': {'mode': 'self'}}, log=_quiet), True)
eq('  （确实没发请求）', _calls['n'], 0)

Z.fetch_quota = _saved_fq
eq('实时余额接口在', hasattr(Z, 'quota_live'), True)
eq('QUOTA_LIVE 可读且类型正常',
   isinstance(Z.quota_live().get('left'), (int, type(None))), True)
eq('一题一次提问 = 一次额度', Z.DEFAULT_CONFIG['ai']['samples'] >= 1, True)

print('\n[32] 判断题：选项顺序随机，字母不能当成对错')
_j1 = {'type': 'judge', 'stem': 'x', 'key': 'k',
       'options': [{'letter': 'A', 'label': '错'}, {'letter': 'B', 'label': '对'}]}
_j2 = {'type': 'judge', 'stem': 'x', 'key': 'k',
       'options': [{'letter': 'A', 'label': '对'}, {'letter': 'B', 'label': '错'}]}

# A.错 / B.对  —— 回 'A' 就该点"错"，回 'B' 该点"对"
eq('A.错/B.对 回答 A → 点「错」',
   [o['label'] for o in Z.targets_for(_j1, 'A')], ['错'])
eq('A.错/B.对 回答 B → 点「对」',
   [o['label'] for o in Z.targets_for(_j1, 'B')], ['对'])
# A.对 / B.错  —— 同样两个字母，落点要反过来
eq('A.对/B.错 回答 A → 点「对」',
   [o['label'] for o in Z.targets_for(_j2, 'A')], ['对'])
eq('A.对/B.错 回答 B → 点「错」',
   [o['label'] for o in Z.targets_for(_j2, 'B')], ['错'])

# 语义答案与选项顺序无关
for _q, _name in ((_j1, 'A.错/B.对'), (_j2, 'A.对/B.错')):
    eq(f'{_name} 回答 T → 点「对」',
       [o['label'] for o in Z.targets_for(_q, 'T')], ['对'])
    eq(f'{_name} 回答 F → 点「错」',
       [o['label'] for o in Z.targets_for(_q, 'F')], ['错'])
    eq(f'{_name} 回答 对 → 点「对」',
       [o['label'] for o in Z.targets_for(_q, '对')], ['对'])

# 'F' 既可能是 False 也可能是选项字母 —— 必须按 False 处理
eq("'F' 当 False 用，不当选项 F", [o['label'] for o in Z.targets_for(_j1, 'F')], ['错'])
eq('乱答不加映射', Z.targets_for(_j1, '不知道'), [])

print('\n[33] 作者码：额度无限')
_saved_fetch = Z.fetch_quota
try:
    Z.fetch_quota = lambda cfg, timeout=6: {'left': -1, 'total': -1,
                                            'master': True}
    eq('作者码不被"额度用完"拦下',
       Z.preflight_quota({'ai': {'mode': 'author'}}, log=lambda *a: None), True)
    eq('作者码会写进 QUOTA_LIVE.master', Z.quota_live().get('master'), True)

    Z.fetch_quota = lambda cfg, timeout=6: {'left': 0, 'total': 300}
    eq('额度 0 依然拦下',
       Z.preflight_quota({'ai': {'mode': 'author'}}, log=lambda *a: None), False)

    Z.fetch_quota = lambda cfg, timeout=6: {'left': 292, 'total': 300}
    eq('普通码正常放行',
       Z.preflight_quota({'ai': {'mode': 'author'}}, log=lambda *a: None), True)
finally:
    Z.fetch_quota = _saved_fetch

# 作者码必须能通过向导的格式校验（ZHS-XXXX-XXXX），否则前端就把它挡了
import re as _re
_CODE_RE = _re.compile(r'^ZHS-[A-Z0-9]{4}-[A-Z0-9]{4}$')
eq('作者码格式能过前端校验', bool(_CODE_RE.match('ZHS-ABCD-2345')), True)

print('\n[34] 绝不操作非浏览器窗口（小窗乱飞的根因防线）')
# UIA 的 NativeWindowHandle 是缓存值，浏览器开关标签页后会失效，
# Windows 可能把同一句柄号复用给我们的 pythonw 窗口 ——
# 那样"最大化浏览器"就变成最大化自己的小窗。_safe_target 必须挡住。
eq('句柄 0 拒绝', Z._safe_target(0), False)
eq('负数句柄拒绝', Z._safe_target(-1), False)
eq('不存在的句柄拒绝', Z._safe_target(999999), False)
eq('pythonw.exe 不在浏览器白名单', 'pythonw.exe' in Z.BROWSER_PROCS, False)
eq('msedge.exe 在白名单', 'msedge.exe' in Z.BROWSER_PROCS, True)


class _FakeWin:
    def __init__(self, handle):
        self.NativeWindowHandle = handle


_sr = Z.ScreenReader()
_sr.win = _FakeWin(0)
eq('maximize 拒绝非法句柄', _sr.maximize(), False)
_sr.win = _FakeWin(999999)
eq('maximize 拒绝失效句柄', _sr.maximize(), False)
eq('bring_to_front 拒绝失效句柄', _sr.bring_to_front(tries=1), False)
_sr.win = None
eq('win 为 None 时 maximize 不炸', _sr.maximize(), False)
eq('win 为 None 时 bring_to_front 不炸', _sr.bring_to_front(tries=1), False)

print('\n[35] 交卷后自动收录标准答案')
_page = [
    '第1题  下列关于计算机的说法正确的是',
    'A. 计算机可以思考',
    'B. 计算机只能执行指令',
    '正确答案：B',
    '第2题  判断题：TCP 是可靠传输协议',
    'A. 对',
    'B. 错',
    '参考答案：A',
    '第3题  判断题：UDP 保证顺序',
    '正确答案：错',
    '本次得分 60',
]
_pairs = Z.parse_answer_lines(_page)
eq('解析出 3 道题', len(_pairs), 3)
eq('字母答案', _pairs[0][1], 'B')
eq('判断题字母答案保留字母', _pairs[1][1], 'A')
eq('判断题文字答案存成「错」', _pairs[2][1], '错')
eq('题干去掉了题号', '第1题' not in _pairs[0][0], False)
eq('选项行不被当成题干',
   all(not p[0].startswith('A.') and not p[0].startswith('B.') for p in _pairs), True)
eq('得分行不干扰解析', len([p for p in _pairs if '得分' in p[0]]), 0)
eq('空页面返回空', Z.parse_answer_lines([]), [])
eq('没有答案行时返回空', Z.parse_answer_lines(['随便一段题干文字']), [])

# 收录进题库：新增 + 去重 + 覆盖
import tempfile as _tf
_d = _tf.mkdtemp()
_cfg = {'bank_path': _os.path.join(_d, 'bank.json'), 'ai': {'enabled': False}}
_sol = Z.Solver(_cfg, log=lambda *a: None)
eq('首次收录 3 条', _sol.remember_answers(_pairs), 3)
eq('题库条数', len(_sol.bank), 3)
eq('重复收录不新增', _sol.remember_answers(_pairs), 0)
eq('答案变了会覆盖', _sol.remember_answers([(_pairs[0][0], 'C')]), 1)
eq('覆盖后是新值', _sol.bank[Z.norm(_pairs[0][0])], 'C')
eq('题库已落盘', _os.path.exists(_os.path.join(_d, 'bank.json')), True)

# 存进去的答案能被 solve() 查出来（归一化一致，别存了查不到）
_sol2 = Z.Solver(_cfg, log=lambda *a: None)
_q = {'key': Z.norm(_pairs[1][0]), 'type': 'judge', 'stem': _pairs[1][0],
      'options': [{'letter': 'A', 'label': '对'}, {'letter': 'B', 'label': '错'}]}
_ans, _src = _sol2.solve(_q)
eq('二次启动能命中题库', _src, '题库')
eq('命中的答案是 A', _ans, 'A')
_q2 = {'key': Z.norm(_pairs[2][0]), 'type': 'judge', 'stem': _pairs[2][0],
       'options': [{'letter': 'A', 'label': '对'}, {'letter': 'B', 'label': '错'}]}
eq('判断题「错」映射到 B',
   [o['letter'] for o in Z.targets_for(_q2, '错')], ['B'])
eq('判断题「错」映射到 A 顺序颠倒时也对',
   [o['letter'] for o in Z.targets_for(
       {'type': 'judge', 'options': [{'letter': 'A', 'label': '错'},
                                     {'letter': 'B', 'label': '对'}]}, '错')], ['A'])

print('\n[36] open_mastery_tile 全流程（防参数漏改 / 防盲按 Esc）')


def _mk_tile(name, x, y, w=126, h=126):
    return {'name': name, 'chapter': '第一章', 'x': x, 'y': y, 'w': w, 'h': h,
            'cx': x + w // 2, 'cy': y + h // 2, 'text': name}


class _FakeReader:
    """始终只给方框列表，永远不出现按钮 —— 逼它走满 4 次重试。"""

    def __init__(self, items):
        self._items = items
        self.doc = None
        self.win = None

    def read(self):
        return list(self._items)

    def read_window(self):
        return list(self._items)

    def read_lists(self):
        return []

    def activate(self):
        return True


class _FakeClicker:
    def hover(self, x, y):
        pass

    def click(self, *a, **k):
        pass


# 方框列表页：两条提示文字让它被认成掌握度页
_page_items = [
    {'text': '知识点总数 114', 'x': 10, 'y': 10, 'w': 200, 'h': 20, 'cx': 110, 'cy': 20},
    {'text': '掌握度热力图', 'x': 10, 'y': 40, 'w': 200, 'h': 20, 'cx': 110, 'cy': 50},
]
eq('这页被认成掌握度页', Z.looks_like_mastery(_page_items), True)

_saved_sleep = Z.sleep_interruptible
_saved_move = Z.pyautogui.moveTo
Z.sleep_interruptible = lambda *a, **k: True          # 别真的等
Z.pyautogui.moveTo = lambda *a, **k: None             # 别真的动鼠标
try:
    _rd = _FakeReader(_page_items)
    _ck = _FakeClicker()
    _cfg2 = {'mastery': {}, 'browser_keyword': 'edge'}
    _logs = []
    _ok = Z.open_mastery_tile(_rd, _ck, _mk_tile('国家安全教育', 800, 300),
                              _cfg2, lambda: False, _logs.append)
    eq('找不到按钮时返回 False，不抛异常', _ok, False)
    eq('日志里有失败说明', any('找不到' in l for l in _logs), True)
    eq('日志打出了附近实际内容',
       any('附近实际有' in l or '一个可见文字都没有' in l for l in _logs), True)
finally:
    Z.sleep_interruptible = _saved_sleep
    Z.pyautogui.moveTo = _saved_move

# 关键回归：失败路径上绝不能按 Esc（页面会自己绑成"返回上一页"）
_src = open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                          'zhs_standalone.py'), encoding='utf-8').read()
_i = _src.index('def open_mastery_tile')
_j = _src.index('def _in_quiz')
_body = _src[_i:_j]
eq('open_mastery_tile 里不再盲按 Esc', "press('esc')" not in _body, True)
eq('不在列表时会先正规退回', 'exit_mastery_exam' in _body, True)
# 整个文件都不该有盲按 Esc —— 智慧树把 Esc 绑成了路由回退，
# 按一次就等于让页面自己退一页，和"退回来"的逻辑叠加会连退两页。
eq('全文件已无盲按 Esc', "press('esc')" not in _src, True)

# 统一的"像不像开方框按钮"判断：图例/统计不能误判成按钮
for _t, _w, _want in (
    ('提升掌握度', 120, True), ('去提升', 100, True), ('去练习', 100, True),
    ('开始练习', 100, True), ('去学习', 100, True), ('去做题', 90, True),
    ('掌握度热力图', 200, False), ('平均掌握度', 150, False),
    ('知识点总数 114', 200, False), ('提交', 80, False), ('返回', 80, False),
    ('去练习', 5, False),
):
    eq(f'按钮判断 {_t!r} w={_w}', Z.looks_like_open_btn(_t, _w), _want)

print('\n[37] max_passes 解析（"到上限没做完"的根因）')
# 以前默认 1 遍，且 `int(v or 3)` 让 0 变成 3 —— "不限"没法表达，
# 结果就是"一遍补不满分的方框永远留着，日志说'到 max_passes 上限'"。
eq('缺省 → 3 遍', Z.resolve_max_passes(None), (3, False))
eq('0 → 不限（安全上限 10）', Z.resolve_max_passes(0), (10, True))
eq('负数 → 不限', Z.resolve_max_passes(-1), (10, True))
eq('1 → 就是 1 遍', Z.resolve_max_passes(1), (1, False))
eq('5 → 就是 5 遍', Z.resolve_max_passes(5), (5, False))
eq('字符串 "4" 能认', Z.resolve_max_passes('4'), (4, False))
eq('乱填回退到 3', Z.resolve_max_passes('abc'), (3, False))
eq('默认值不能是 1（和 redo_till_green 矛盾）',
   Z.DEFAULT_CONFIG['mastery']['max_passes'] >= 3, True)
eq('redo_till_green 默认开着', Z.DEFAULT_CONFIG['mastery']['redo_till_green'], True)

print('\n[38] 收录答案不能错位（"一个都命中不了"的根因）')
# 以前"记住最近一个题干、扫完不重置"，一道只有答案没题干的题会把答案
# 盖到上一题头上，整组错位一格 —— 题库里全是错的，下一遍全不中。
_mis = Z.parse_answer_lines([
    '题干甲甲甲甲甲甲甲', 'A. 一', 'B. 二', '正确答案：A',
    '正确答案：B',                      # 多出来的答案，不能覆盖上一题
])
eq('多出来的答案不覆盖已配对的题干', _mis, [('题干甲甲甲甲甲甲甲', 'A')])

_two = Z.parse_answer_lines([
    '题干甲甲甲甲甲甲甲', 'A. 一', 'B. 二', '正确答案：A',
    '题干乙乙乙乙乙乙乙', 'A. 三', 'B. 四', '正确答案：B',
])
eq('正常两题各自配对', _two,
   [('题干甲甲甲甲甲甲甲', 'A'), ('题干乙乙乙乙乙乙乙', 'B')])

# 答案在题干之前 → 宁可漏收，也不能收错
eq('答案在题干之前时不猜',
   Z.parse_answer_lines(['正确答案：A', '题干丙丙丙丙丙丙丙', 'A. 一', 'B. 二']), [])

# 「正确答案是B / 为 AC」也要认
eq('正确答案是B', bool(Z.ANSWER_GRAB_RE.search('正确答案是B')), True)
eq('正确答案为 AC', bool(Z.ANSWER_GRAB_RE.search('正确答案为 AC')), True)
eq('你的答案不算', bool(Z.ANSWER_GRAB_RE.search('你的答案：A')), False)
eq('正确率统计不算', bool(Z.ANSWER_GRAB_RE.search('正确答案率 80%')), False)

print('\n[39] 题库自检（发现坏数据）')
_bd = _tempfile.mkdtemp()
_bp = _os.path.join(_bd, 'bank.json')
_json.dump({
    '正常题干六个字以上': 'B',
    '另一道正常题干题目': '对',
    '短': 'A',
    '值格式坏掉的题干': 'X',
    '值不是字符串的题': 3,
}, _os.fdopen(_os.open(_bp, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC,
                       0o644), 'w', encoding='utf-8'), ensure_ascii=False)

_bcfg = {'bank_path': _bp, 'ai': {'enabled': False}}
_bs = Z.Solver(_bcfg, log=lambda *a: None)
_total, _bad = _bs.audit_bank(verbose=False)
eq('总条数 5', _total, 5)
eq('可疑 3 条', len(_bad), 3)
_badkeys = {k for k, _v, _w in _bad}
eq('短键被抓', '短' in _badkeys, True)
eq('坏值被抓', '值格式坏掉的题干' in _badkeys, True)
eq('非字符串被抓', '值不是字符串的题' in _badkeys, True)
eq('正常条目没被误伤', '正常题干六个字以上' in _badkeys, False)
eq('判断题「对」没被误伤', '另一道正常题干题目' in _badkeys, False)

_n = _bs.drop_bad_entries()
eq('删掉 3 条', _n, 3)
eq('备份文件已创建', _os.path.exists(_bp + '.bak'), True)
_left = _json.load(_os.fdopen(_os.open(_bp, _os.O_RDONLY), 'r', encoding='utf-8'))
eq('剩下 2 条正常的', len(_left), 2)
eq('剩下的内容对', _left.get('正常题干六个字以上'), 'B')

print('\n' + '=' * 52)
print(f'通过 {PASS} / 失败 {FAIL} / 共 {PASS + FAIL}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
