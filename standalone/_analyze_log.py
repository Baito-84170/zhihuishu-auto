# -*- coding: utf-8 -*-
"""体检 ai_log.jsonl：找正确率杀手。"""
import json
import re
import sys
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')

path = 'ai_log.jsonl'
rows = []
with open(path, encoding='utf-8') as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass

print(f'共 {len(rows)} 条作答记录\n')

print('=== 题型分布 ===')
for k, v in Counter(r.get('type') for r in rows).most_common():
    print(f'  {k:<8} {v}')

print('\n=== 答案形态分布 ===')
def shape(a):
    a = str(a or '')
    if a in ('T', 'F'):
        return f'判断题字母 {a}'
    if re.fullmatch(r'[A-H]+', a):
        return f'选项字母（{len(a)} 个）'
    return f'其它：{a!r}'

for k, v in Counter(shape(r.get('answer')) for r in rows).most_common():
    print(f'  {k:<16} {v}')

print('\n=== 多选题选了几个 ===')
multi = [r for r in rows if r.get('type') == 'multi']
for k, v in sorted(Counter(len(str(r.get('answer') or '')) for r in multi).items()):
    print(f'  选 {k} 个: {v} 次')
opt_counts = Counter(len(r.get('options') or []) for r in multi)
print('  多选题的选项总数分布:', dict(sorted(opt_counts.items())))

print('\n=== 判断题的选项长什么样（前 6 条）===')
for r in [r for r in rows if r.get('type') == 'judge'][:6]:
    print(f"  答案={r.get('answer')!r}  选项={r.get('options')}")
    print(f"    题干: {r.get('stem','')[:60]}")

print('\n=== 可疑题干（太短 / 像 DOM 标识 / 含乱码）===')
bad = []
for r in rows:
    s = (r.get('stem') or '').strip()
    why = None
    if len(s) < 8:
        why = '太短'
    elif re.fullmatch(r'[a-z0-9\-_]+', s):
        why = '像 DOM id'
    elif s.count('?') + s.count('？') > 1:
        why = '多个问号'
    elif '\ufffd' in s:
        why = '有乱码'
    if why:
        bad.append((why, s[:50], r.get('answer')))
print(f'  {len(bad)} 条可疑')
for w, s, a in bad[:12]:
    print(f'  [{w}] {s}  → {a}')

print('\n=== 采样投票分布（分歧说明题目本身有歧义）===')
disagree = 0
for r in rows:
    v = r.get('votes') or {}
    if len(v) > 1:
        disagree += 1
if rows:
    print(f'  有分歧的题: {disagree} / {len(rows)} = {disagree/len(rows)*100:.0f}%')
for r in rows:
    v = r.get('votes') or {}
    if len(v) > 1:
        print(f"    {v}  最终={r.get('answer')}  {r.get('stem','')[:44]}")
        if disagree > 10:
            break

print('\n=== 多选题答案 vs 选项数（选全了没）===')
allsel = 0
for r in multi:
    a = str(r.get('answer') or '')
    n = len(r.get('options') or [])
    if n and len(a) == n:
        allsel += 1
        if allsel <= 6:
            print(f"  全选 {a}/{n}: {r.get('stem','')[:50]}")
print(f'  多选题里选全的比例: {allsel}/{len(multi)}')
