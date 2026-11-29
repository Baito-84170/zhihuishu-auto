#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 打包脚本（PyInstaller）
================================================================================
用法：
    python build_exe.py                 控制台版（能看到报错，先验证用）
    python build_exe.py --windowed      无控制台版（交付用）
    python build_exe.py --windowed --onefile   单文件版

为什么不用 .ps1：PowerShell 5.1 在没有 BOM 时按 ANSI(GBK) 读脚本，
中文注释会把 param() 块解析坏（实测报 "Unexpected token ')'"）。
Python 天生 UTF-8，省事。

产物：
    dist/ZHS-Assistant/ZHS-Assistant.exe    ← 双击这个
    dist/ZHS-Assistant/config.json          ← 改这里的 api_key
    dist/ZHS-Assistant/使用说明.txt
================================================================================
"""

import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

README_TXT = """智慧树答题 · 使用说明
====================================

启动
    双击 ZHS-Assistant.exe

第一次用
    1. 编辑同目录的 config.json，填 AI 的 api_key（默认是 DeepSeek）
    2. 打开浏览器，进智慧树的题目页，**确认那个标签在最前面**
    3. 程序里依次点：扫描 → 干跑 → 开始

三个按钮
    扫描    只读页面，不动鼠标，用来确认识别对不对
    干跑    算出答案并显示"将点哪里"，仍然不动鼠标
    开始    真的点击（会先检查页面像不像作业页，再弹确认）

停止
    按 Esc，或点「停止」，或把鼠标甩到屏幕左上角

置顶
    窗口右上角的开关。关掉之后窗口就能被别的窗口盖住

出问题了
    1. 先点「扫描」，看"读到 N 个文本节点 / 识别到 N 道题"
       · 识别到 0 道：题目页不是当前标签，或者这页没有单选/多选/判断题
       · 日志里出现"选项 x 不一致"：先别点「开始」，把日志发出来
    2. config.json 里 "dry_run": true 可以强制只识别不点击
    3. ai_log.jsonl 记录每道题的题干和答案，事后对答案用
    4. 页面结构变了导致识别错乱时，删掉同目录的 config.json 会回到默认设置

依赖
    需要系统装有 WebView2 Runtime（Win10/11 和装过 Edge 的机器基本都有）
    没有的话去 https://developer.microsoft.com/microsoft-edge/webview2/ 装 Evergreen

免责
    仅用于学习和研究。
"""


def run(cmd, **kw):
    print('>', ' '.join(cmd))
    return subprocess.call(cmd, **kw)


def main():
    ap = argparse.ArgumentParser(description='打包成 exe')
    ap.add_argument('--windowed', action='store_true', help='不显示控制台窗口')
    ap.add_argument('--onefile', action='store_true', help='打成单个 exe（启动稍慢）')
    ap.add_argument('--name', default='ZHS-Assistant')
    args = ap.parse_args()

    os.chdir(HERE)

    print('=== 清理旧产物 ===')
    for p in ('build', 'dist', args.name + '.spec'):
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        elif os.path.isfile(p):
            os.remove(p)

    cmd = [sys.executable, '-m', 'PyInstaller',
           '--noconfirm', '--clean',
           '--windowed' if args.windowed else '--console',
           '--onefile' if args.onefile else '--onedir',
           '--name', args.name,

           # 界面文件必须打进去（运行时从 sys._MEIPASS 读）
           '--add-data', 'webui.html;.',

           # pywebview 的 WebView2 原生 DLL / .NET 程序集
           '--collect-all', 'webview',
           '--collect-all', 'clr_loader',
           '--collect-all', 'pythonnet',
           '--collect-all', 'comtypes',

           # uiautomation 的原生 DLL（UIAutomationClient_VC140_X64.dll）只在
           # 包目录里，PyInstaller 的 ctypes 扫描抓不到 —— 不 collect 的话
           # exe 能启动，一「扫描」就找不到 DLL。
           '--collect-all', 'uiautomation',

           # 瘦身：cv2+numpy 是 pyscreeze 的可选依赖（找图用），我们只发鼠标事件，
           # 完全不碰；pyscreeze 里是 try/except ImportError 包的，排除掉照常跑。
           # 这俩占 137MB，砍掉后整包从 200MB 降到 60MB 左右。
           '--exclude-module', 'cv2',
           '--exclude-module', 'numpy',
           '--exclude-module', 'comtypes.test',

           # 这几个是动态导入的，静态分析抓不全
           '--hidden-import', 'uiautomation',
           '--hidden-import', 'pyautogui',
           '--hidden-import', 'pyscreeze',
           '--hidden-import', 'pymsgbox',
           '--hidden-import', 'mouseinfo',

           'zhs_desktop.py']

    print('=== PyInstaller 打包 ===')
    if run(cmd) != 0:
        raise SystemExit('PyInstaller 失败')

    target = 'dist' if args.onefile else os.path.join('dist', args.name)

    print('=== 摆配置文件 ===')
    shutil.copy2('config.template.json', os.path.join(target, 'config.json'))
    bank = os.path.join(target, 'bank.json')
    if not os.path.exists(bank):
        with open(bank, 'w', encoding='utf-8') as f:
            f.write('{}')
    with open(os.path.join(target, '使用说明.txt'), 'w', encoding='utf-8-sig') as f:
        f.write(README_TXT)

    exe = os.path.join(target, args.name + '.exe')
    size = os.path.getsize(exe) / 1024 / 1024
    print()
    print('=== 完成 ===')
    print(f'  exe : {os.path.abspath(exe)}')
    print(f'  大小: {size:.1f} MB')
    print(f'  目录: {os.path.abspath(target)}')


if __name__ == '__main__':
    main()
