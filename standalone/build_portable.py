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
    # clr 是 pythonnet 装的 shim（site-packages/clr.py，就 5 行），
    # 没有它 import clr 直接 ModuleNotFoundError，pywebview 会报
    # "You must have pythonnet installed"。
    # cffi / pycparser / _cffi_backend 是 clr_loader 的硬依赖：clr_loader.netfx
    # 里 import cffi，缺了它 pythonnet 会抛
    # "Failed to create a default .NET runtime ... netfx" —— 看起来像没装 .NET，
    # 实际是打包漏了 cffi。_cffi_backend 是编译好的 .pyd，别漏。
    # 这两个坑都漏过，见 CHANGELOG。
    'clr', 'cffi', 'pycparser', '_cffi_backend',
]
SKIP_DIRS = {'__pycache__', 'test', 'tests'}

# 我们自己要带过去的文件
APP_FILES = ['zhs_desktop.py', 'zhs_web.py', 'zhs_standalone.py', 'webui.html',
             'selfcheck.py']
CMD_FILES = ['启动.cmd', '排错启动.cmd', '环境自检.cmd']

LAUNCH_SILENT = None   # 已改为读实体文件 启动.cmd
LAUNCH_DEBUG = None    # 已改为读实体文件 排错启动.cmd

README = """智慧树答题 · 免安装版
====================================

启动
    双击  启动.cmd          （不弹黑框）
    双击  排错启动.cmd      （起不来时用，会先自检再启动，能看到完整报错）
    双击  环境自检.cmd      （只检查环境，不启动，结果写进 selfcheck.log）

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
    VC++ 2015-2022 x64 运行库（大部分机器已有）

打不开 / 闪一下就没了
    1. 先双击  环境自检.cmd ，看哪一项是 FAIL（结果也写进 selfcheck.log）
    2. 再双击  排错启动.cmd ，它会把完整报错留在窗口里
    3. 程序自己崩溃时会在同目录留下  启动失败.log ，同时弹一个提示框
    最常见的两个原因：
      · WebView2 没装 → 去微软官网下「常青独立安装程序 x64」
      · VC++ 运行库缺失 → 装 VC++ 2015-2022 x64 后重启

    起不来也不会把你卡死：程序会自己依次退到
      Edge 独立窗口（干净小窗，置顶可用） → 默认浏览器（无置顶）。

免责
    仅用于学习和研究。
"""


def log(*a):
    print(*a, flush=True)


def copy_package(name, src_roots, dst_sp):
    """目录包整块复制；单文件包（bottle.py）和编译扩展（_cffi_backend*.pyd）单独处理。"""
    import glob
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
        # 编译扩展：_cffi_backend.cp314-win_amd64.pyd 这种，名字待 ABI 后缀
        for pat in (name + '*.pyd', name + '*.so', name + '*.pyd.*'):
            hits = glob.glob(os.path.join(root, pat))
            if hits:
                for h in hits:
                    dst_ext = os.path.join(dst_sp, os.path.basename(h))
                    if not os.path.exists(dst_ext):
                        shutil.copy2(h, dst_ext)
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
        # 绝对不要打开 import site：那会把 %APPDATA%\Python\...\site-packages
        # 也塞进 sys.path，于是开发机上"跑得通"的包，到干净机器上就缺模块。
        # clr.py 就是这么被漏掉的 —— 本机从用户目录读到了，别人机器上直接崩。
        f.write('#import site\n')
    log(f'  ._pth 已改写: {pth_name}（已禁用用户 site-packages，保证环境干净）')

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
    # 内容以 standalone/ 下的实体文件为准，不再内嵌字符串，免得两边不同步
    for name in CMD_FILES:
        src = os.path.join(HERE, name)
        dst = os.path.join(OUT, name)
        with open(src, encoding='ascii') as f:
            body = f.read()
        with open(dst, 'w', encoding='ascii', newline='\r\n') as f:
            f.write(body)

    total = sum(os.path.getsize(os.path.join(r, fn))
                for r, _, fs in os.walk(OUT) for fn in fs)
    log('')
    log('=== 完成 ===')
    log(f'  目录: {OUT}')
    log(f'  大小: {total / 1024 / 1024:.1f} MB')


if __name__ == '__main__':
    main()
