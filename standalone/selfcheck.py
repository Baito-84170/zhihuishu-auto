# -*- coding: utf-8 -*-
"""环境自检：把每个依赖单独试一遍，缺什么直接说清楚。"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
LINES = []


def say(s=''):
    print(s)
    LINES.append(s)


def try_import(name, label=None):
    label = label or name
    try:
        m = __import__(name)
        ver = getattr(m, '__version__', '') or ''
        say(f'  [OK]   {label:<18} {ver}')
        return True
    except Exception as e:
        say(f'  [FAIL] {label:<18} {type(e).__name__}: {e}')
        return False


def main():
    say('=' * 60)
    say('智慧树助手 · 环境自检')
    say('=' * 60)
    say(f'程序目录 : {HERE}')
    say(f'Python   : {sys.version.split()[0]}  {sys.executable}')
    say(f'位数     : {"64" if sys.maxsize > 2**32 else "32"} 位')
    say(f'打包模式 : {"是" if getattr(sys, "frozen", False) else "否"}')
    say('')

    say('--- 运行时路径 ---')
    for p in sys.path:
        if p:
            say(f'  {p}')
    pth = [f for f in os.listdir(HERE) if f.endswith('._pth')] if os.path.isdir(HERE) else []
    for f in pth:
        say(f'  ._pth: {f}')
        try:
            with open(os.path.join(HERE, f), encoding='utf-8', errors='replace') as fh:
                for ln in fh.read().splitlines():
                    if ln.strip() and not ln.strip().startswith('#'):
                        say(f'      {ln.strip()}')
        except Exception:
            pass
    say('')

    say('--- 依赖 ---')
    ok = True
    for mod, label in (
        ('webview', 'pywebview'),
        ('bottle', 'bottle'),
        ('proxy_tools', 'proxy_tools'),
        ('pythonnet', 'pythonnet'),
        ('clr_loader', 'clr_loader'),
        ('comtypes', 'comtypes'),
        ('uiautomation', 'uiautomation'),
        ('pyautogui', 'pyautogui'),
        ('PIL', 'Pillow'),
    ):
        ok = try_import(mod, label) and ok
    say('')

    say('--- .NET（pythonnet 需要）---')
    try:
        import clr  # noqa: F401
        say('  [OK]   clr 加载成功')
    except Exception as e:
        ok = False
        say(f'  [FAIL] clr: {type(e).__name__}: {e}')
        # 真凶往往藏在 cause 链里（ClrLoader.dll 加载失败、找不到 CLR ...）
        depth = 0
        cur = e
        while cur is not None and depth < 5:
            inner = getattr(cur, '__cause__', None) or getattr(cur, '__context__', None)
            if inner is None or inner is cur:
                break
            cur = inner
            depth += 1
            say(f'         原因{depth}: {type(cur).__name__}: {cur}')
        say('         需要 .NET Framework 4.7.2+（Win10/11 自带），'
            '并且要有 VC++ 2015-2022 x64 运行库')
        say('         pythonnet 起不来时，程序会自动改用浏览器模式，功能不受影响')
    say('')

    say('--- pythonnet 的运行时文件 ---')
    try:
        import pythonnet
        pn = os.path.dirname(pythonnet.__file__)
        for rel in (('runtime', 'Python.Runtime.dll'),
                    ('cli', 'Python.Runtime.dll')):
            p = os.path.join(pn, *rel)
            if os.path.exists(p):
                say(f'  [OK]   {rel[0]}/{rel[1]}  {os.path.getsize(p)} 字节')
                break
        else:
            say('  [!!]   没找到 Python.Runtime.dll')
    except Exception as e:
        say(f'  [??]   {type(e).__name__}: {e}')
    try:
        import clr_loader
        cl = os.path.dirname(clr_loader.__file__)
        hits = []
        for root, _d, fs in os.walk(cl):
            for f in fs:
                if f.lower().endswith('.dll'):
                    hits.append(os.path.relpath(os.path.join(root, f), cl))
        for rel in hits:
            say(f'  [OK]   clr_loader/{rel}')
        if not hits:
            say('  [!!]   clr_loader 里没有 DLL')
    except Exception as e:
        say(f'  [??]   {type(e).__name__}: {e}')
    say('')

    say('--- WebView2 运行时（界面靠它）---')
    try:
        import winreg
        found = []
        for root, path in (
            (winreg.HKEY_LOCAL_MACHINE,
             r'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients'
             r'\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'),
            (winreg.HKEY_LOCAL_MACHINE,
             r'SOFTWARE\Microsoft\EdgeUpdate\Clients'
             r'\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'),
            (winreg.HKEY_CURRENT_USER,
             r'SOFTWARE\Microsoft\EdgeUpdate\Clients'
             r'\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'),
        ):
            try:
                with winreg.OpenKey(root, path) as k:
                    v, _ = winreg.QueryValueEx(k, 'pv')
                    if v:
                        found.append(v)
            except Exception:
                pass
        if found:
            say(f'  [OK]   已安装，版本 {found[0]}')
        else:
            say('  [!!]   注册表里没找到 WebView2')
            hints = [
                r'C:\Program Files (x86)\Microsoft\EdgeWebView\Application',
                r'C:\Program Files\Microsoft\EdgeWebView\Application',
            ]
            hit = [h for h in hints if os.path.isdir(h)]
            if hit:
                say(f'         但存在目录 {hit[0]}，大概率能用')
            else:
                ok = False
                say('         装一下：https://developer.microsoft.com/microsoft-edge/webview2/')
    except Exception as e:
        say(f'  [??]   检查失败: {e}')
    say('')

    say('--- VC++ 运行库（uiautomation 的 DLL 需要）---')
    sys32 = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
    for dll in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        p = os.path.join(sys32, dll)
        if os.path.exists(p):
            say(f'  [OK]   {dll}')
        else:
            ok = False
            say(f'  [FAIL] {dll} 缺失 —— 装 VC++ 2015-2022 x64 运行库')
    say('')

    say('--- uiautomation 自带的 DLL ---')
    try:
        import uiautomation
        d = os.path.dirname(uiautomation.__file__)
        say(f'  {d}')
        dlls = []
        for root, _dirs, files in os.walk(d):
            for f in files:
                if f.lower().endswith('.dll'):
                    dlls.append(os.path.join(root, f))
        for full in dlls:
            rel = os.path.relpath(full, d)
            say(f'  [OK]   {rel}  {os.path.getsize(full)} 字节')
        if not dlls:
            ok = False
            say('  [FAIL] 一个 dll 都没有 —— 这个包不完整，重新解压')
        elif not any('X64' in os.path.basename(f).upper() for f in dlls):
            ok = False
            say('  [FAIL] 没有 X64 的 DLL，64 位 Python 用不了')
    except Exception as e:
        ok = False
        say(f'  [FAIL] 读不到: {type(e).__name__}: {e}')
    say('')

    say('--- 端口 8765 ---')
    try:
        import socket
        s = socket.socket()
        try:
            s.bind(('127.0.0.1', 8765))
            say('  [OK]   8765 空闲')
        finally:
            s.close()
    except Exception as e:
        say(f'  [!!]   8765 被占用（{e}），程序会自动往后找端口，不影响')
    say('')

    say('=' * 60)
    say('结论: ' + ('全部通过，可以启动' if ok else '上面标 FAIL 的必须先解决'))
    say('=' * 60)

    try:
        with open(os.path.join(HERE, 'selfcheck.log'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(LINES))
        print(f'\n结果已写入 {os.path.join(HERE, "selfcheck.log")}')
    except Exception:
        pass
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
