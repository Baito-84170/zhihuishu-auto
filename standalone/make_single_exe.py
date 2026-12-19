# -*- coding: utf-8 -*-
"""
把便携文件夹打成**单文件 exe**。

产物：dist\\智慧树助手.exe
  一个 exe 就够，不需要旁边放 runtime / .py / .cmd。
  首次运行时自解压到 %LOCALAPPDATA%\\ZHS-Assistant\\_runtime\\，之后复用。

依赖：Windows 自带的 csc.exe（.NET Framework 4.x），不需要装任何东西。

用法：
  python make_single_exe.py
"""
import io
import os
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'dist', 'ZHS-Assistant-Portable')
OUT_DIR = os.path.join(HERE, 'dist')
LAUNCH_CS = os.path.join(HERE, 'launcher', 'Launcher.cs')
ICON = os.path.join(HERE, 'launcher', 'app.ico')
EXE_NAME = '智慧树助手.exe'

INCLUDE_DIRS = ('runtime', 'assets')
INCLUDE_FILES = (
    'zhs_desktop.py', 'zhs_web.py', 'zhs_standalone.py', 'zhs_chapters.py',
    'zhs_popup_vision.py', 'webui.html', 'selfcheck.py',
    'config.default.json', '使用说明.txt',
    # 漏了它日志里会显示"启动 v?"，而且 selfcheck 读不到版本
    'VERSION',
    # 建快捷方式（单文件版的 exe 自己可以拖着建，但留着不碍事）
    'make_shortcut.py',
)


def find_csc():
    """找 Windows 自带的 C# 编译器。"""
    roots = [
        os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                     'Microsoft.NET', 'Framework64'),
        os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                     'Microsoft.NET', 'Framework'),
    ]
    cands = []
    for r in roots:
        if not os.path.isdir(r):
            continue
        for name in sorted(os.listdir(r), reverse=True):
            p = os.path.join(r, name, 'csc.exe')
            if os.path.isfile(p):
                cands.append(p)
    return cands[0] if cands else ''


def build_payload(zip_path, version):
    print('=== 打 payload.zip ===')
    if not os.path.isdir(SRC):
        print(f'[XX] 找不到 {SRC} —— 先跑一次 pack_release.py')
        return False

    n = 0
    total = 0
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for d in INCLUDE_DIRS:
            root = os.path.join(SRC, d)
            if not os.path.isdir(root):
                print(f'  [!] 缺目录 {d}/')
                continue
            for base, dirs, files in os.walk(root):
                dirs[:] = [x for x in dirs if x != '__pycache__']
                for f in files:
                    if f.endswith('.pyc'):
                        continue
                    full = os.path.join(base, f)
                    arc = os.path.relpath(full, SRC).replace('\\', '/')
                    try:
                        z.write(full, arc)
                        n += 1
                        total += os.path.getsize(full)
                    except PermissionError:
                        print(f'  [!] 跳过被占用: {arc}')
        for f in INCLUDE_FILES:
            full = os.path.join(SRC, f)
            if not os.path.isfile(full):
                print(f'  [!] 缺文件 {f}')
                continue
            z.write(full, f)
            n += 1
            total += os.path.getsize(full)
        z.writestr('.version', version)

    size = os.path.getsize(zip_path)
    print(f'  {n} 个文件，原始 {total / 1048576:.1f} MB -> 压缩后 {size / 1048576:.1f} MB')

    # 校验：源码目录里该带的文件，payload 里必须都有。
    # 之前漏了 VERSION，日志里显示"启动 v?"，线上才发现。
    import zipfile as _zf
    with _zf.ZipFile(zip_path) as z:
        have = set(z.namelist())
    must = set(INCLUDE_FILES) | {'runtime/pythonw.exe', 'runtime/python.exe',
                                 'webui.html', 'VERSION'}
    missing = sorted(x for x in must if x not in have and not x.startswith('runtime/'))
    if missing:
        print(f'  [XX] payload 缺文件: {missing}')
        return False
    runtime_ok = any(x.startswith('runtime/') for x in have)
    if not runtime_ok:
        print('  [XX] payload 里没有 runtime/')
        return False
    print('  [OK] 必需文件齐全')
    return True


def compile_exe(csc, zip_path, exe_path, version):
    print('=== 编译启动器 ===')
    if not os.path.isfile(LAUNCH_CS):
        print(f'[XX] 找不到 {LAUNCH_CS}')
        return False

    parts = (version.split('.') + ['0', '0', '0'])[:4]
    asm_ver = '.'.join(parts)
    attrs = os.path.join(HERE, 'launcher', '_version.cs')
    with io.open(attrs, 'w', encoding='utf-8') as f:
        f.write(f'[assembly: System.Reflection.AssemblyVersion("{asm_ver}")]\n')
        f.write(f'[assembly: System.Reflection.AssemblyInformationalVersion("{version}")]\n')

    cmd = [
        csc,
        '/nologo',
        '/target:winexe',
        '/platform:anycpu',
        '/optimize+',
        f'/out:{exe_path}',
        f'/resource:{zip_path},payload.zip',
        '/reference:System.IO.Compression.dll',
        '/reference:System.IO.Compression.FileSystem.dll',
        '/reference:System.Windows.Forms.dll',
        '/reference:System.Drawing.dll',
        attrs,
        LAUNCH_CS,
    ]
    if os.path.exists(ICON):
        cmd.insert(4, f'/win32icon:{ICON}')

    print('  ' + os.path.basename(csc) + ' ...')
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        out = (p.stdout or b'').decode('mbcs', 'replace')
        err = (p.stderr or b'').decode('mbcs', 'replace')
        print('[XX] 编译失败')
        print(out[-2500:])
        print(err[-2500:])
        return False
    print(f'  [OK] {os.path.basename(exe_path)}  '
          f'{os.path.getsize(exe_path) / 1048576:.1f} MB')
    return True


def main():
    version = open(os.path.join(HERE, 'VERSION'), encoding='utf-8').read().strip()
    csc = find_csc()
    if not csc:
        print('[XX] 找不到 csc.exe（Windows 自带，通常在 '
              r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\)')
        return 1
    print(f'版本 {version}')
    print(f'csc  {csc}')

    zip_path = os.path.join(OUT_DIR, 'payload.zip')
    exe_path = os.path.join(OUT_DIR, EXE_NAME)
    try:
        if not build_payload(zip_path, version):
            return 1
        if not compile_exe(csc, zip_path, exe_path, version):
            return 1
    finally:
        try:
            os.remove(zip_path)
        except Exception:
            pass

    print()
    print('可以发出去的文件：')
    print(f'  {exe_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
