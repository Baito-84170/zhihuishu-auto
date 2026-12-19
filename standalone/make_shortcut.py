# -*- coding: utf-8 -*-
"""
创建桌面快捷方式（以及开始菜单项）。

为什么要有这个文件：
  用户每次都要进文件夹双击「启动.cmd」，很麻烦；而且解压到哪一层全靠自己记。
  这里生成一个真正的 .lnk，带图标、指向绝对路径，双击就开。

用法（在程序目录里）：
  runtime\\python.exe make_shortcut.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _desktop_dir():
    """桌面真实路径 —— 可能是 OneDrive 重定向过的，不能拼字面量。"""
    try:
        import ctypes
        from ctypes import wintypes

        CSIDL_DESKTOPDIRECTORY = 0x0010
        SHGFP_TYPE_CURRENT = 0
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        r = ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_DESKTOPDIRECTORY, None, SHGFP_TYPE_CURRENT, buf)
        if r == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    for env in ('OneDrive', 'OneDriveConsumer', 'USERPROFILE'):
        base = os.environ.get(env)
        if base:
            d = os.path.join(base, 'Desktop')
            if os.path.isdir(d):
                return d
    return os.path.join(os.path.expanduser('~'), 'Desktop')


def _start_menu_dir():
    try:
        import ctypes
        from ctypes import wintypes

        CSIDL_PROGRAMS = 0x0002
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        r = ctypes.windll.shell32.SHGetFolderPathW(
            None, CSIDL_PROGRAMS, None, 0, buf)
        if r == 0 and buf.value:
            return buf.value
    except Exception:
        pass
    base = os.environ.get('APPDATA')
    if base:
        return os.path.join(base, 'Microsoft', 'Windows', 'Start Menu', 'Programs')
    return ''


def _make_lnk(lnk_path, target, args='', workdir='', icon='', desc=''):
    """
    用 WScript.Shell 建快捷方式。

    通过临时 .vbs 调过去，而不是把一长串 PowerShell 塞进命令行 ——
    中文路径和引号在 cmd / pwsh 里转义太容易出错。
    """
    vbs = f'''Set sh = CreateObject("WScript.Shell")
Set lnk = sh.CreateShortcut("{_esc(lnk_path)}")
lnk.TargetPath = "{_esc(target)}"
lnk.Arguments = "{_esc(args)}"
lnk.WorkingDirectory = "{_esc(workdir)}"
lnk.IconLocation = "{_esc(icon)}"
lnk.Description = "{_esc(desc)}"
lnk.WindowStyle = 1
lnk.Save
'''
    fd, tmp = tempfile.mkstemp(suffix='.vbs')
    os.close(fd)
    try:
        # VBScript 文件要 ANSI/UTF-16 才能带中文路径，写 UTF-16LE 最稳
        with open(tmp, 'w', encoding='utf-16') as f:
            f.write(vbs)
        p = subprocess.run(['cscript', '//nologo', '//B', tmp],
                           capture_output=True, timeout=20)
        if p.returncode != 0:
            err = (p.stdout or b'').decode('mbcs', 'replace').strip()
            return False, err or f'cscript 退出码 {p.returncode}'
        return os.path.exists(lnk_path), ''
    except Exception as e:
        return False, f'{type(e).__name__}: {e}'
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _esc(s):
    """VBScript 字符串里双引号要写成两个。"""
    return (s or '').replace('"', '""')


def main():
    launcher = os.path.join(HERE, '启动.cmd')
    if not os.path.exists(launcher):
        print(f'[XX] 找不到 {launcher}')
        return 1

    icon = ''
    for name in ('app.ico', 'favicon.ico'):
        p = os.path.join(HERE, name)
        if os.path.exists(p):
            icon = p
            break
    if not icon:
        # 没图标就用 cmd 的图标，至少不是白纸
        icon = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                            'System32', 'cmd.exe')

    made = []
    desk = _desktop_dir()
    if desk and os.path.isdir(desk):
        lnk = os.path.join(desk, '智慧树助手.lnk')
        ok, err = _make_lnk(lnk, launcher, workdir=HERE, icon=icon,
                            desc='智慧树助手 · 免安装版')
        print(('[OK] 桌面快捷方式：' + lnk) if ok else f'[XX] 桌面快捷方式失败: {err}')
        if ok:
            made.append(lnk)

    sm = _start_menu_dir()
    if sm:
        try:
            os.makedirs(sm, exist_ok=True)
            lnk2 = os.path.join(sm, '智慧树助手.lnk')
            ok2, err2 = _make_lnk(lnk2, launcher, workdir=HERE, icon=icon,
                                  desc='智慧树助手 · 免安装版')
            print(('[OK] 开始菜单：' + lnk2) if ok2 else f'[XX] 开始菜单失败: {err2}')
            if ok2:
                made.append(lnk2)
        except Exception as e:
            print(f'[XX] 开始菜单失败: {e}')

    print()
    print(f'快捷方式指向: {launcher}')
    print('注意：这是**绝对路径**。把程序文件夹挪到别处后，')
    print('      快捷方式会失效 —— 到新位置再运行一次本脚本即可。')
    return 0 if made else 1


if __name__ == '__main__':
    sys.exit(main())
