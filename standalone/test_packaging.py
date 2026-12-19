# -*- coding: utf-8 -*-
"""桌面快捷方式 + 单文件 exe 的构建检查。

**不弹窗、不真的启动程序**：只验证脚本逻辑和产物存在性。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import make_shortcut as MS  # noqa: E402

N = 0
FAIL = 0


def ok(cond, label):
    global N, FAIL
    N += 1
    # 控制台是 GBK 时，某些字符打不出来会导致测试自己崩 —— 兜一层
    try:
        text = f'  {"[OK]" if cond else "[XX]"} {label}'
        print(text)
    except UnicodeEncodeError:
        print(f'  {"[OK]" if cond else "[XX]"} <含不可打印字符>')
    if not cond:
        FAIL += 1


# ══════════════════════════════════════════════════════════
print('\n[1] 快捷方式脚本的路径探测')
# ══════════════════════════════════════════════════════════
_desk = MS._desktop_dir()
ok(isinstance(_desk, str) and len(_desk) > 3, f'找得到桌面: {_desk}')
ok(os.path.isdir(_desk), '桌面目录确实存在')
# 不能靠拼字符串 —— OneDrive 会把桌面重定向
ok(MS._desktop_dir() == _desk, '多次调用结果一致')

_sm = MS._start_menu_dir()
ok(isinstance(_sm, str) and len(_sm) > 3, f'找得到开始菜单: {_sm}')


# ══════════════════════════════════════════════════════════
print('\n[2] VBScript 字符串转义')
# ══════════════════════════════════════════════════════════
ok(MS._esc('') == '', '空串')
ok(MS._esc('abc') == 'abc', '普通串不变')
ok(MS._esc('a"b') == 'a""b', '双引号变两个（VBScript 规矩）')
ok(MS._esc(r'C:\路 径\x.lnk') == r'C:\路 径\x.lnk', '中文和空格不动')


# ══════════════════════════════════════════════════════════
print('\n[3] 真的建一个快捷方式（到临时目录，不碰桌面）')
# ══════════════════════════════════════════════════════════
import tempfile  # noqa: E402
import shutil  # noqa: E402

_tmp = tempfile.mkdtemp()
try:
    target = os.path.join(HERE, '启动.cmd')
    lnk = os.path.join(_tmp, '测试 快捷方式.lnk')
    okc, err = MS._make_lnk(lnk, target, workdir=HERE,
                            icon=os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                                              'System32', 'cmd.exe'),
                            desc='测试')
    ok(okc, f'创建成功{"" if okc else "：" + str(err)}')
    ok(os.path.exists(lnk), '.lnk 文件确实生成')
    ok(os.path.getsize(lnk) > 0, '.lnk 不是空文件')

    # 用 COM 读回来核对内容。把结果写到文件再读，避开控制台编码。
    ps = (
        '$sh = New-Object -ComObject WScript.Shell;'
        f'$s = $sh.CreateShortcut("{lnk}");'
        f'Set-Content -LiteralPath "{lnk}.txt" -Value $s.TargetPath -Encoding UTF8;'
        f'Add-Content -LiteralPath "{lnk}.txt" -Value $s.WorkingDirectory -Encoding UTF8'
    )
    subprocess.run(['powershell', '-NoProfile', '-Command', ps],
                   capture_output=True)
    got = []
    try:
        with open(lnk + '.txt', encoding='utf-8-sig') as f:
            got = [x.strip() for x in f.read().splitlines() if x.strip()]
    except Exception:
        pass
    ok(len(got) >= 2 and got[0].strip() == target.strip(),
       f'目标路径正确: {got[0] if got else "（读不到）"}')
    ok(len(got) >= 2 and os.path.normcase(got[1]).rstrip('\\') ==
       os.path.normcase(HERE).rstrip('\\'),
       f'工作目录正确: {got[1] if len(got) > 1 else "（读不到）"}')
finally:
    shutil.rmtree(_tmp, ignore_errors=True)


# ══════════════════════════════════════════════════════════
print('\n[4] 单文件 exe 构建脚本')
# ══════════════════════════════════════════════════════════
import make_single_exe as ME  # noqa: E402

ok(hasattr(ME, 'find_csc'), '有 find_csc')
ok(hasattr(ME, 'build_payload'), '有 build_payload')
ok(hasattr(ME, 'compile_exe'), '有 compile_exe')
_csc = ME.find_csc()
ok(bool(_csc), f'找得到 csc.exe: {_csc or "（没有，将无法构建）"}')
ok('runtime' in ME.INCLUDE_DIRS, 'payload 包含 runtime')
ok('assets' in ME.INCLUDE_DIRS, 'payload 包含 assets（成绩弹窗模板）')
ok('webui.html' in ME.INCLUDE_FILES, 'payload 包含 webui.html')
ok('zhs_chapters.py' in ME.INCLUDE_FILES, 'payload 包含章节模块')
ok('config.default.json' in ME.INCLUDE_FILES, 'payload 包含出厂配置')
ok('config.json' not in ME.INCLUDE_FILES, 'payload 不含用户配置')
# 漏了 VERSION 会让日志显示"启动 v?"，线上才发现 —— 锁住
ok('VERSION' in ME.INCLUDE_FILES, 'payload 包含 VERSION（否则日志显示 v?）')
ok('make_shortcut.py' in ME.INCLUDE_FILES, 'payload 包含建快捷方式脚本')

# build_payload 里有自检：必需文件缺一个就失败
_me_src = open(os.path.join(HERE, 'make_single_exe.py'), encoding='utf-8').read()
ok('payload 缺文件' in _me_src, 'build_payload 会校验必需文件')
ok('必需文件齐全' in _me_src, '校验通过时有明确输出')

_exe = os.path.join(HERE, 'dist', '智慧树助手.exe')
if os.path.exists(_exe):
    ok(os.path.getsize(_exe) > 5 * 1024 * 1024,
       f'exe 体积合理: {os.path.getsize(_exe) / 1048576:.1f} MB')
    # PE 头：MZ
    with open(_exe, 'rb') as f:
        ok(f.read(2) == b'MZ', 'exe 是合法 PE 文件')
else:
    print('  （exe 还没构建，跳过体积检查）')


# ══════════════════════════════════════════════════════════
print('\n[5] 发布脚本会一起上传两个产物')
# ══════════════════════════════════════════════════════════
_pub = open(os.path.join(HERE, '发布.py'), encoding='utf-8').read()
ok('EXE_CN' in _pub and 'EXE_ASCII' in _pub, '发布了 exe 的两个文件名')
ok("make_single_exe.py" in _pub, '发布会调用 exe 构建')
ok('assets.append(exe_en)' in _pub, 'exe 会被加进上传列表')

_pk = open(os.path.join(HERE, 'pack_release.py'), encoding='utf-8').read()
ok('make_shortcut.py' in _pk, '免安装包里带建快捷方式脚本')
ok('建快捷方式.cmd' in _pk, '免安装包里带建快捷方式的 cmd')
ok('单文件 exe' in _pk, '使用说明里提到了单文件版')

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
