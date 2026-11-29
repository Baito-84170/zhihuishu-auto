# -*- coding: utf-8 -*-
"""枚举所有 Document（含后台标签页），找出作业/考试页"""
import sys
import re
sys.stdout.reconfigure(encoding='utf-8')

from zhs_standalone import ScreenReader

reader = ScreenReader('edge')
if not reader.connect():
    print('❌ 连不上')
    sys.exit(1)

# 手动枚举所有 Document
import uiautomation as auto

docs = []
stack = [(reader.win, 0)]
while stack:
    node, d = stack.pop(0)
    if d > 24:
        continue
    try:
        if node.ControlTypeName == 'DocumentControl':
            docs.append(node)
            continue
        kids = node.GetChildren()
    except Exception:
        continue
    for c in kids:
        stack.append((c, d + 1))

print(f'找到 {len(docs)} 个 Document\n')

EXAM_HINT = re.compile(r'提交作业|下一题|保存作业|总题数|题号|分数|交卷')

for i, doc in enumerate(docs):
    items = reader._dump(doc, max_nodes=3000)
    texts = [x for x in items if len(x['text']) >= 2]
    exam_hits = [x['text'][:40] for x in texts if EXAM_HINT.search(x['text'])]
    print(f'--- Document #{i}  cls={doc.ClassName!r}  name={(doc.Name or "")[:40]!r} ---')
    print(f'    文本节点 {len(texts)} 个，考试特征 {len(exam_hits)} 处')
    if exam_hits:
        print(f'    ★ 考试特征: {exam_hits[:5]}')
        print(f'    前 25 条:')
        for it in sorted(texts, key=lambda x: (x['y'], x['x']))[:25]:
            print(f"      ({it['x']:5d},{it['y']:5d}) {it['text'][:64]}")
    print()
