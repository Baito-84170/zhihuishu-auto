# -*- coding: utf-8 -*-
"""
AI 连通性 + 答题正确性测试（不点页面任何东西）
读当前作业页 → 识别题 → 调 AI → 打印答案和将点击坐标
"""
import sys
import time
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import (ScreenReader, group_questions, targets_for,
                            load_config, Solver, build_prompt, parse_answer)


def main():
    cfg = load_config('config.json')
    ai = cfg['ai']
    print(f'AI: enabled={ai["enabled"]} model={ai["model"]} key={"已填" if ai["api_key"] else "空"}\n')

    if not ai['enabled'] or not ai['api_key']:
        print('❌ AI 没开或没 key，先在 config.json 配好')
        return 1

    r = ScreenReader(cfg['browser_keyword'])
    if not r.connect():
        print('❌ 连不上浏览器 —— 确认作业页在最前面')
        return 1
    items = r.read()
    qs = group_questions(items)
    print(f'读到 {len(items)} 节点，识别 {len(qs)} 题\n')

    if not qs:
        print('⚠️ 没识别到题目，当前页面可能不是作业页')
        return 1

    solver = Solver(cfg)

    for i, q in enumerate(qs, 1):
        print('=' * 74)
        print(f'[题 {i}] 题型={q["type"]}')
        print(f'题干: {q["stem"]}')
        for o in q['options']:
            print(f'   {o["letter"]}. {o["label"]}')
        print('\n--- 发给 AI 的提示词 ---')
        print(build_prompt(q, reasoning=bool(ai.get('reasoning'))))
        print('--- 调用中 ---')

        t0 = time.time()
        ans, how = solver.solve(q)
        dt = time.time() - t0

        print(f'\n结果: {ans!r}  来源={how}  耗时={dt:.2f}s')
        if ans:
            tg = targets_for(q, ans)
            if tg:
                for t in tg:
                    print(f'   → 将点击 ({t["cx"]},{t["cy"]})  {t["letter"]}. {t["label"]}')
            else:
                print(f'   ⚠️ 答案 {ans} 没法映射到选项')
        else:
            print('   ⚠️ AI 没给出可用答案')

    print('\n' + '=' * 74)
    print(f'统计: 题库 {solver.stats["bank"]} · AI {solver.stats["ai"]} · 未命中 {solver.stats["miss"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
