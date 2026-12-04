# -*- coding: utf-8 -*-
"""
环境自检：把每个依赖单独试一遍，缺什么直接说清楚。

    python selfcheck.py                完整检查（依赖 + 机器环境）
    python selfcheck.py --package-only 只验包完整性（打包时用）

两条铁律：
  · 每个模块都必须来自本目录。以前只 import 不管来源，开发机上从
    %APPDATA%\\Python\\...\\site-packages 读到就"自检通过"，换台干净机器
    立刻 ModuleNotFoundError —— pywebview 那句 "You must have pythonnet
    installed" 就是这么来的，实际缺的是 clr.py 和 cffi。
  · 报错要指对人。缺 Python 模块就说缺模块，别把锅甩给 .NET。
"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
LINES = []
# --package-only：只在打包时用，只验"包里到底有没有这些模块"，
# 跳过 WebView2 / VC++ / 端口这些跟具体机器相关的检查（否则在哪台机器打包就绑哪台）。
PACKAGE_ONLY = '--package-only' in sys.argv


def read_version():
    try:
        with open(os.path.join(HERE, 'VERSION'), encoding='utf-8') as f:
            return f.read().strip() or '?'
    except Exception:
        return '?'


def say(s=''):
    print(s)
    LINES.append(s)


def _inside(path):
    try:
        a = os.path.normcase(os.path.abspath(path))
        b = os.path.normcase(os.path.abspath(HERE))
        return a == b or a.startswith(b + os.sep)
    except Exception:
        return True


def try_import(name, label=None):
    """导入 + 来源校验。模块必须来自本目录，否则说明包里其实没有它。"""
    label = label or name
    try:
        m = __import__(name)
        ver = getattr(m, '__version__', '') or ''
        path = getattr(m, '__file__', '') or ''
        if path and os.path.isabs(path) and not _inside(path):
            say(f'  [FAIL] {label:<18} 不在包里！实际来自 {path}')
            return False
        say(f'  [OK]   {label:<18} {ver}')
        return True
    except Exception as e:
        say(f'  [FAIL] {label:<18} {type(e).__name__}: {e}')
        return False


def walk_files(root, exts):
    out = []
    for base, _dirs, files in os.walk(root):
        for f in files:
            if any(f.lower().endswith(x) for x in exts):
                out.append(os.path.join(base, f))
    return out


def check_paths():
    say('--- 运行时路径 ---')
    for p in sys.path:
        if p:
            flag = '' if _inside(p) else '   ← 包外！'
            say(f'  {p}{flag}')
    try:
        pth = [f for f in os.listdir(HERE) if f.endswith('._pth')]
    except Exception:
        pth = []
    for f in pth:
        say(f'  ._pth: {f}')
        try:
            with open(os.path.join(HERE, f), encoding='utf-8', errors='replace') as fh:
                for ln in fh.read().splitlines():
                    t = ln.strip()
                    if t and not t.startswith('#'):
                        say(f'      {t}')
                    elif t.startswith('#import site'):
                        say('      （用户 site-packages 已禁用，环境是干净的）')
        except Exception:
            pass
    say('')


def check_deps():
    say('--- 依赖 ---')
    ok = True
    for mod, label in (
        ('webview', 'pywebview'),
        ('bottle', 'bottle'),
        ('proxy_tools', 'proxy_tools'),
        ('pythonnet', 'pythonnet'),
        ('clr_loader', 'clr_loader'),
        ('cffi', 'cffi'),
        ('pycparser', 'pycparser'),
        ('comtypes', 'comtypes'),
        ('uiautomation', 'uiautomation'),
        ('pyautogui', 'pyautogui'),
        ('PIL', 'Pillow'),
    ):
        ok = try_import(mod, label) and ok
    say('')
    return ok


def check_mouse_motion():
    """实际计算运动曲线；只 import pyautogui 检不出可选依赖缺失。"""
    say('--- 鼠标平滑移动计算（不会移动鼠标）---')
    try:
        import zhs_standalone as core
        values = [core.ease_out_quad(t) for t in (0, 0.5, 1)]
        if values != [0, 0.75, 1]:
            raise ValueError(f'运动曲线结果异常: {values}')
        say('  [OK]   内置平滑曲线可用，不依赖 pytweening')
        say('')
        return True
    except Exception as e:
        say(f'  [FAIL] 鼠标移动计算: {type(e).__name__}: {e}')
        say('')
        return False


def check_popup_assets():
    say('--- 成绩弹窗图片识别资源 ---')
    try:
        from zhs_popup_vision import _template
        for name in ('result-return.png', 'result-practice.png'):
            image = _template(name)
            if image.width < 40 or image.height < 10:
                raise ValueError(f'{name} 尺寸异常')
        say('  [OK]   返回作业考试/练一练双模板可用')
        say('')
        return True
    except Exception as e:
        say(f'  [FAIL] 图片识别资源: {type(e).__name__}: {e}')
        say('')
        return False


def check_clr():
    say('--- .NET（pythonnet 需要）---')
    try:
        import clr  # noqa: F401
        say('  [OK]   clr 加载成功（.NET 运行时可用）')
        say('')
        return True
    except ModuleNotFoundError as e:
        say(f'  [FAIL] clr: 包里没有这个模块 —— {e}')
        say('         这是打包漏了 site-packages/clr.py，跟 .NET 无关；'
            '换一个完整的包即可。')
        say('')
        return False
    except Exception as e:
        say(f'  [FAIL] clr: {type(e).__name__}: {e}')
        # 真凶往往藏在 cause 链里（缺 cffi、ClrLoader.dll 加载失败、找不到 CLR ...）
        cur, depth = e, 0
        first_cause = getattr(e, '__cause__', None) or getattr(e, '__context__', None)
        while cur is not None and depth < 5:
            inner = getattr(cur, '__cause__', None) or getattr(cur, '__context__', None)
            if inner is None or inner is cur:
                break
            cur = inner
            depth += 1
            say(f'         原因{depth}: {type(cur).__name__}: {cur}')
        if isinstance(first_cause, ModuleNotFoundError):
            say('         缺的是上面那个 Python 模块，不是 .NET —— 打包问题，'
                '补进包里就好')
        else:
            say('         到这一步才轮到 .NET Framework 4.7.2+ 和 '
                'VC++ 2015-2022 x64 运行库')
        say('')
        return False


def check_pythonnet_files():
    say('--- pythonnet 的运行时文件 ---')
    try:
        import pythonnet
        pn = os.path.dirname(pythonnet.__file__)
        for rel in (('runtime', 'Python.Runtime.dll'), ('cli', 'Python.Runtime.dll')):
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
        dlls = walk_files(cl, ('.dll',))
        for full in dlls:
            say(f'  [OK]   clr_loader/{os.path.relpath(full, cl)}')
        if not dlls:
            say('  [!!]   clr_loader 里没有 DLL')
    except Exception as e:
        say(f'  [??]   {type(e).__name__}: {e}')
    say('')


def check_webview2():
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
            say('')
            return True
        say('  [!!]   注册表里没找到 WebView2')
        hints = [r'C:\Program Files (x86)\Microsoft\EdgeWebView\Application',
                 r'C:\Program Files\Microsoft\EdgeWebView\Application']
        hit = [h for h in hints if os.path.isdir(h)]
        if hit:
            say(f'         但存在目录 {hit[0]}，大概率能用')
            say('')
            return True
        say('         装一下：https://developer.microsoft.com/microsoft-edge/webview2/')
        say('         （没装也能用：程序会自动退到 Edge 独立窗口 / 浏览器）')
    except Exception as e:
        say(f'  [??]   检查失败: {e}')
    say('')
    return False


def check_vcruntime():
    say('--- VC++ 运行库（uiautomation / ClrLoader 的 DLL 需要）---')
    sys32 = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
    ok = True
    for dll in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        if os.path.exists(os.path.join(sys32, dll)):
            say(f'  [OK]   {dll}')
        else:
            ok = False
            say(f'  [FAIL] {dll} 缺失 —— 装 VC++ 2015-2022 x64 运行库')
    say('')
    return ok


def check_uia_dlls():
    say('--- uiautomation 自带的 DLL ---')
    try:
        import uiautomation
        d = os.path.dirname(uiautomation.__file__)
        say(f'  {d}')
        dlls = walk_files(d, ('.dll',))
        for full in dlls:
            say(f'  [OK]   {os.path.relpath(full, d)}  {os.path.getsize(full)} 字节')
        if not dlls:
            say('  [FAIL] 一个 dll 都没有 —— 这个包不完整，重新解压')
            say('')
            return False
        if not any('X64' in os.path.basename(f).upper() for f in dlls):
            say('  [FAIL] 没有 X64 的 DLL，64 位 Python 用不了')
            say('')
            return False
    except Exception as e:
        say(f'  [FAIL] 读不到: {type(e).__name__}: {e}')
        say('')
        return False
    say('')
    return True


def check_port():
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


def main():
    say('=' * 60)
    say(f'智慧树助手 · 环境自检   v{read_version()}')
    if PACKAGE_ONLY:
        say('（打包模式：只验包完整性，跳过机器相关检查）')
    say('=' * 60)
    say(f'程序目录 : {HERE}')
    say(f'Python   : {sys.version.split()[0]}  {sys.executable}')
    say(f'位数     : {"64" if sys.maxsize > 2**32 else "32"} 位')
    say(f'打包模式 : {"是" if getattr(sys, "frozen", False) else "否"}')
    say('')

    check_paths()
    ok = check_deps()
    ok = check_mouse_motion() and ok
    ok = check_popup_assets() and ok
    ok = check_clr() and ok
    check_pythonnet_files()
    ok = check_uia_dlls() and ok

    if PACKAGE_ONLY:
        say('--- 机器相关检查（WebView2 / VC++ / 端口）---')
        say('  打包模式跳过')
        say('')
    else:
        check_webview2()          # 缺了也能跑（会自动降级），只提示不判死
        ok = check_vcruntime() and ok
        check_port()

    say('=' * 60)
    if ok:
        say('结论: 全部通过，可以启动' if not PACKAGE_ONLY
            else '结论: 包是完整的，可以发出去')
    else:
        say('结论: 上面标 FAIL 的必须先解决')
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
