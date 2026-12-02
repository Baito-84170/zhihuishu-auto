# -*- coding: utf-8 -*-
"""验证崩溃兜底链路：写日志 + 不弹框（ZHS_NO_DIALOG=1）。"""
import os
import sys

os.environ['ZHS_NO_DIALOG'] = '1'
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import zhs_desktop as d  # noqa: E402

if os.path.exists(d.FAIL_LOG):
    os.remove(d.FAIL_LOG)

msg = ('Traceback (most recent call last):\n'
       '  File "zhs_desktop.py", line 1, in <module>\n'
       'RuntimeError: 模拟崩溃 —— 这行必须原样落盘\n')
d._fatal(msg)

assert os.path.exists(d.FAIL_LOG), '日志没写出来'
text = open(d.FAIL_LOG, encoding='utf-8').read()
assert '模拟崩溃' in text, '中文丢了'
assert 'RuntimeError' in text, '异常类型丢了'
print('[OK] _fatal 写入', d.FAIL_LOG, len(text), '字符')
print('--- 日志内容 ---')
print(text)
os.remove(d.FAIL_LOG)
print('[OK] 清理完成')
