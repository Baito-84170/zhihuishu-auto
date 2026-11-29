#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 免安装便携包
================================================================================
为什么不用 PyInstaller 的 exe：
    这台机器开着 Smart App Control（强制执行）。它会拦掉一切"未签名且没信誉"的
    PE，实测连自签名证书 + 导入 CurrentUser\\Root + TrustedPublisher 都不放行
    （SAC 只认微软的云端信誉）。所以 exe 在本机永远起不来。

    换成：官方签名的 python.exe 当宿主 + 我们的代码保持 .py。
    主进程是微软/PSF 信任的二进制，不触发 SAC，也不要求目标机器装 Python。

产物：
    dist-portable/
        启动.cmd            ← 双击这个（静默启动）
        排错启动.cmd        ← 起不来时用这个，能看到报错
        zhs_desktop.py / zhs_web.py / zhs_standalone.py / webui.html
        config.json         ← 改这里的 api_key
        使用说明.txt
        runtime/            ← 内置 Python 3.14.7 + 依赖库
================================================================================
"""

import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'dist', 'ZHS-Assistant-Portable')
RUNTIME = os.path.join(OUT, 'runtime')
EMBED_ZIP = os.path.join(os.environ.get('TEMP', '.'), 'py-embed.zip')

# 要一起带走的包（从本机已装好的环境复制，版本就是验证过的那些）
PACKAGES = [
    'webview', 'pythonnet', 'clr_loader', 'comtypes',
    'uiautomation', 'pyautogui', 'pyscreeze', 'pymsgbox', 'mouseinfo',
    'PIL', 'bottle', 'proxy_tools',
    'typing_extensions', 'packaging', 'setuptools',
    'pygetwindow', 'pyrect', 'pyperclip',
]
SKIP_DIRS = {'__pycache__', 'test', 'tests'}

# 我们自己要带过去的文件
APP_FILES = ['zhs_desktop.py', 'zhs_web.py', 'zhs_standalone.py', 'webui.html']

LAUNCH_SILENT = '''@echo off
rem Pure ASCII on purpose: cmd.exe mis-decodes UTF-8 batch files.
cd /d "%~dp0"
if not exist "runtime\\pythonw.exe" goto :broken
start "" "%~dp0runtime\\pythonw.exe" "%~dp0zhs_desktop.py"
exit /b 0
:broken
echo.
echo  [!] runtime\\pythonw.exe not found. Unzip the whole folder.
pause
exit /b 1
'''

LAUNCH_DEBUG = '''@echo off
rem Pure ASCII. Shows errors in a console - use this when the silent launcher
rem does nothing at all.
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
"%~dp0runtime\\python.exe" "%~dp0zhs_desktop.py"
echo.
echo  --- exited with %errorlevel% ---
pause
'''

README = """智慧树答题 · 免安装版
====================================

启动
    双击  启动.cmd          （不弹黑框）
    双击  排错启动.cmd      （起不来时用，能看到报错）

第一次用
    1. 编辑同目录的 config.json，确认 "ai"."api_key" 是你的 key
    2. 浏览器打开智慧树的题目页，**确认那个标签在最前面**
    3. 程序里依次点：扫描 → 干跑 → 开始

三个按钮
    扫描    只读页面，不动鼠标，用来确认识别对不对
    干跑    算出答案并显示"将点哪里"，仍然不动鼠标
    开始    真的点击（先检查页面像不像作业页，再二次确认）

自动提交
    config.json 里 "auto_submit": true 时，答完最后一题会自动点「提交」，
    按提示等 3 秒（按 Esc 或点「停止」可以取消），然后过二次确认。
    不想让它自动交卷就改成 false。

停止
    按 Esc，或点「停止」，或把鼠标甩到屏幕左上角

为什么是 cmd 而不是 exe
    这台机器开着 Smart App Control，会拦掉所有未签名 exe（自签名也不行）。
    所以用内置的官方 python.exe 当宿主，代码保持 .py —— 一样是双击即用，
    而且目标机器不需要装 Python。

依赖
    WebView2 Runtime（Win10/11 和装过 Edge 的机器基本都有）
    .NET Framework 4.8（Win10 1809+ 自带）

免责
    仅用于学习和研究。
"""


def log(*a):
    print(*a, flush=True)


def copy_package(name, src_roots, dst_sp):
    """目录包整块复制；单文件包（bottle.py / typing_extensions.py）单独处理。"""
    for root in src_roots:
        src_dir = os.path.join(root, name)
        if os.path.isdir(src_dir):
            dst = os.path.join(dst_sp, name)
            if not os.path.exists(dst):
                shutil.copytree(src_dir, dst, ignore=shutil.ignore_patterns(*SKIP_DIRS))
            return True
        src_py = os.path.join(root, name + '.py')
        if os.path.isfile(src_py):
            dst_py = os.path.join(dst_sp, name + '.py')
            if not os.path.exists(dst_py):
                shutil.copy2(src_py, dst_py)
            return True
    return False


def main():
    if not os.path.exists(EMBED_ZIP):
        raise SystemExit(f'找不到 {EMBED_ZIP}，先下载 python-3.14.7-embed-amd64.zip')

    log('=== 清理 ===')
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(RUNTIME, exist_ok=True)

    log('=== 解压内置 Python ===')
    with zipfile.ZipFile(EMBED_ZIP) as z:
        z.extractall(RUNTIME)

    # embeddable 包默认把标准库路径写死在 ._pth 里，要加上我们的应用目录和 site-packages
    pth_name = None
    for f in os.listdir(RUNTIME):
        if f.endswith('._pth'):
            pth_name = f
            break
    if not pth_name:
        raise SystemExit('没找到 ._pth 文件')
    with open(os.path.join(RUNTIME, pth_name), 'w', encoding='utf-8', newline='\r\n') as f:
        f.write('python314.zip\n')
        f.write('.\n')
        f.write('..\n')                       # 让 zhs_desktop.py 能被 import
        f.write('Lib\\site-packages\n')        # 依赖库
        f.write('import site\n')
    log(f'  ._pth 已改写: {pth_name}')

    log('=== 复制依赖库 ===')
    src_roots = [
        os.path.join(os.environ['APPDATA'], 'Python', 'Python314', 'site-packages'),
        os.path.join(os.path.dirname(sys.executable), 'Lib', 'site-packages'),
    ]
    dst_sp = os.path.join(RUNTIME, 'Lib', 'site-packages')
    os.makedirs(dst_sp, exist_ok=True)

    missing = []
    for name in PACKAGES:
        if not copy_package(name, src_roots, dst_sp):
            missing.append(name)
    log(f'  复制完成，缺失: {missing or "无"}')

    log('=== 复制程序文件 ===')
    for f in APP_FILES:
        shutil.copy2(os.path.join(HERE, f), os.path.join(OUT, f))
    # 分发用模板，不带任何真实 key —— 首次启动由向导让用户自己选
    shutil.copy2(os.path.join(HERE, 'config.template.json'),
                 os.path.join(OUT, 'config.json'))
    with open(os.path.join(OUT, 'bank.json'), 'w', encoding='utf-8') as f:
        f.write('{}')
    with open(os.path.join(OUT, '使用说明.txt'), 'w', encoding='utf-8-sig') as f:
        f.write(README)

    log('=== 写启动脚本 ===')
    # 文件名带中文没问题（内容是纯 ASCII，cmd 不会乱码）
    for name, body in (('启动.cmd', LAUNCH_SILENT), ('排错启动.cmd', LAUNCH_DEBUG)):
        p = os.path.join(OUT, name)
        with open(p, 'w', encoding='ascii', newline='\r\n') as f:
            f.write(body)

    total = sum(os.path.getsize(os.path.join(r, fn))
                for r, _, fs in os.walk(OUT) for fn in fs)
    log('')
    log('=== 完成 ===')
    log(f'  目录: {OUT}')
    log(f'  大小: {total / 1024 / 1024:.1f} MB')


if __name__ == '__main__':
    main()
