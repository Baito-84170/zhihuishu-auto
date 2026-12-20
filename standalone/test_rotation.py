# -*- coding: utf-8 -*-
"""选项随机排列下的题库安全。

智慧树明确提示「选择题选项顺序为随机排列」。
题库只存字母的话，下次同一个字母指向别的内容 —— 会静默答错。
"""
import json
import os
import shutil
import sys
import tempfile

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


def mksingle(letters_labels, stem='搜索引擎的核心功能是什么'):
    opts = [{'letter': L, 'label': t} for L, t in letters_labels]
    return {'key': Z.norm(stem), 'stem': stem, 'type': 'single', 'options': opts}


d = tempfile.mkdtemp()
bp = os.path.join(d, 'bank.json')
cfg = {'bank_path': bp, 'ai': {'enabled': False}}

# ══════════════════════════════════════════════════════════
print('\n[1] 指纹：答案对应哪些选项内容')
# ══════════════════════════════════════════════════════════
q1 = mksingle([('A', '直接生成用户所需的原创内容'),
               ('B', '按照用户输入的查询词，在索引数据库中检索并返回相关信息'),
               ('C', '对互联网上的所有网页进行实时存储'),
               ('D', '仅对图片和视频内容进行搜索')])
fp1 = Z.answer_fingerprint('B', q1)
ok(bool(fp1), f'能算出指纹: {fp1[:36]}…')
ok('索引数据库' in fp1, '指纹里是选项内容，不是字母')
ok(Z.answer_fingerprint('B', q1) == fp1, '同一题多次计算结果稳定')
ok(Z.answer_fingerprint('', q1) == '', '空答案返回空指纹')
ok(Z.answer_fingerprint('Z', q1) == '', '落不到选项上的答案返回空')


# ══════════════════════════════════════════════════════════
print('\n[2] 选项重排后，旧答案必须被识破')
# ══════════════════════════════════════════════════════════
# 同一道题，选项顺序被打乱：原来 B 是"检索相关信息"，现在 B 变成了别人的内容
q2 = mksingle([('A', '仅对图片和视频内容进行搜索'),
               ('B', '直接生成用户所需的原创内容'),
               ('C', '按照用户输入的查询词，在索引数据库中检索并返回相关信息'),
               ('D', '对互联网上的所有网页进行实时存储')])
fp2 = Z.answer_fingerprint('B', q2)
ok(fp1 != fp2, '同样答 B，指纹不同（因为 B 的内容变了）')
ok(Z._answer_fits('B', q2), '光看字母存在与否挡不住（B 确实存在）')
ok(fp1 != fp2, '所以必须靠指纹 —— 这就是为什么要加它')


# ══════════════════════════════════════════════════════════
print('\n[3] solve()：选项重排后不再信题库')
# ══════════════════════════════════════════════════════════
sol = Z.Solver(cfg, log=lambda *a: None)
sol.bank[q1['key']] = 'B'
sol.bank[q1['key'] + Z.FP_SUFFIX] = fp1
sol.save_bank()

sol2 = Z.Solver(cfg, log=lambda *a: None)          # 重新加载，模拟下次启动
ok(sol2.bank.get(q1['key']) == 'B', '题库加载正确')
ok(q1['key'] + Z.FP_SUFFIX in sol2.bank, '指纹键加载后还在（norm 不能吃掉 @fp）')

ans, src = sol2.solve(q1)
ok((ans, src) == ('B', '题库'), f'选项没变时命中题库: {ans}/{src}')

ans2, src2 = sol2.solve(q2)
ok(src2 != '题库', f'选项重排后不再报"题库命中"（实际 {src2}）')
ok(ans2 is None, '且不会给出一个错的答案')

# 没有指纹的老题库（v1.5.0 及以前）依然能用
sol3 = Z.Solver(cfg, log=lambda *a: None)
sol3.bank.pop(q1['key'] + Z.FP_SUFFIX, None)
sol3.save_bank()
sol4 = Z.Solver(cfg, log=lambda *a: None)
ans3, src3 = sol4.solve(q1)
ok((ans3, src3) == ('B', '题库'), f'老题库（无指纹）仍可命中: {ans3}/{src3}')


# ══════════════════════════════════════════════════════════
print('\n[4] 判断题：选项重排也不影响（语义答案）')
# ══════════════════════════════════════════════════════════
qj_a = {'key': 'j1', 'stem': '测试判断题题干够长', 'type': 'judge',
        'options': [{'letter': 'A', 'label': '对'}, {'letter': 'B', 'label': '错'}]}
qj_b = {'key': 'j1', 'stem': '测试判断题题干够长', 'type': 'judge',
        'options': [{'letter': 'A', 'label': '错'}, {'letter': 'B', 'label': '对'}]}
ok([o['letter'] for o in Z.targets_for(qj_a, '对')] == ['A'], 'A.对/B.错 时「对」→A')
ok([o['letter'] for o in Z.targets_for(qj_b, '对')] == ['B'], 'A.错/B.对 时「对」→B')
ok(Z.answer_fingerprint('对', qj_a) == Z.answer_fingerprint('对', qj_b),
   '判断题的指纹与字母位置无关（都是"对"的内容）')


# ══════════════════════════════════════════════════════════
print('\n[5] 题库自检不误判 @fp 条目')
# ══════════════════════════════════════════════════════════
raw = {q1['key']: 'B', q1['key'] + Z.FP_SUFFIX: fp1}
with open(bp, 'w', encoding='utf-8') as f:
    json.dump(raw, f, ensure_ascii=False)
s5 = Z.Solver(cfg, log=lambda *a: None)
total, bad = s5.audit_bank(verbose=False)
ok(total == 2, f'总条数 2（实际 {total}）')
ok(len(bad) == 0, f'@fp 条目没被误判为坏数据（可疑 {len(bad)}）')

shutil.rmtree(d, ignore_errors=True)

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
