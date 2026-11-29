# -*- coding: utf-8 -*-
"""
链路验证（只读，不点任何东西）：
  识别题目 → 合并拆分选项 → 答案映射 → 算出点击坐标 → 检查翻页按钮
用真实作业页跑，不需要 AI key。
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import (ScreenReader, group_questions, targets_for,
                            find_next_button, OPT_RE, EXAM_HINT_RE)


def main():
    r = ScreenReader('edge')
    if not r.connect():
        print('❌ 连不上浏览器（确认作业页在最前面）')
        return
    items = r.read()
    print(f'读到 {len(items)} 个节点\n')

    qs = group_questions(items)
    print(f'{"="*78}')
    print(f'识别到 {len(qs)} 道题')
    print(f'{"="*78}')

    for i, q in enumerate(qs, 1):
        print(f'\n[题 {i}] 题型={q["type"]}')
        print(f'  题干: {q["stem"]}')
        print(f'  题库key: {q["key"][:50]}')
        print(f'  选项:')
        for o in q['options']:
            print(f'    {o["letter"]}. {o["label"]:<20s} 点击中心=({o["cx"]},{o["cy"]})')

        # 模拟任一答案，验证映射+坐标
        letters = [o['letter'] for o in q['options']]
        print(f'  答案映射自检:')
        for cand in letters:
            tg = targets_for(q, cand)
            if len(tg) == 1:
                t = tg[0]
                print(f'    答案 {cand} → 点 ({t["cx"]},{t["cy"]})  "{t["label"][:22]}"')

    # 翻页按钮
    print(f'\n{"="*78}')
    nb = find_next_button(items)
    if nb:
        print(f'✅ 找到翻页按钮: "{nb["text"]}" @({nb["cx"]},{nb["cy"]}) 尺寸={nb["w"]}x{nb["h"]}')
    else:
        print('❌ 没找到翻页按钮（最后一条"下一题"相关文本长什么样？）')
        for it in items:
            if '下一题' in it['text'] or '上一题' in it['text']:
                print(f'   候选: "{it["text"][:60]}" @({it["cx"]},{it["cy"]}) cls={it["cls"]}')

    # 干扰项检查：会不会把答题卡/页脚误当成选项
    print(f'\n{"="*78}')
    print('干扰检查:')
    false_opts = [it for it in items if OPT_RE.match(it['text']) and not any(
        it is o_el for q in qs for o_el in [])]
    # 统计所有像选项的节点 vs 被正确归组的
    all_opt_like = [it for it in items if OPT_RE.match(it['text'])]
    grouped = sum(len(q['options']) for q in qs)
    print(f'  像选项的节点: {len(all_opt_like)} 个，被归入题目: {grouped} 个')
    if len(all_opt_like) > grouped:
        print('  未被归组的多余节点（可能是答题卡或干扰）:')
        for it in all_opt_like:
            txt = it['text'][:40]
            if not any(txt.startswith(o['letter']) for q in qs for o in q['options']):
                print(f'    @({it["cx"]},{it["cy"]}) "{txt}"')


if __name__ == '__main__':
    main()
