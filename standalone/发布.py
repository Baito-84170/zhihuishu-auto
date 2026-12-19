# -*- coding: utf-8 -*-
"""
一键发布：打包 → 提交 → 推送 → 上传 Release 资产 → 校验。

    python 发布.py                 自动提交信息，全流程走完
    python 发布.py -m "改了什么"    自定义提交信息
    python 发布.py --no-upload     只提交推送，不动 Release 资产
    python 发布.py --dry-run       只说会做什么，不动任何东西

为什么要有这个：手推一次是六步（pack_release → add → commit → push →
复制 ASCII 名 → gh release upload --clobber），中间任何一步忘了，
用户下载到的就是旧包。写成一条命令，就不会出现"代码推了、包没换"。
"""
import argparse
import datetime
import os
import shutil
import subprocess
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DIST = os.path.join(HERE, 'dist')
VERSION_FILE = os.path.join(HERE, 'VERSION')
ZIP_CN = '智慧树助手-免安装版.zip'
ZIP_ASCII = 'ZHS-Assistant-Portable.zip'
# 单文件版：客户端只下一个 exe 就能用，不用解压
EXE_CN = '智慧树助手.exe'
EXE_ASCII = 'ZHS-Assistant.exe'
IDENTITY = ('Baito-84170', 'Baito-84170@users.noreply.github.com')
REPO_SLUG = 'Baito-84170/zhihuishu-auto'


def read_version():
    try:
        with open(VERSION_FILE, encoding='utf-8') as f:
            return f.read().strip() or '1.0.0'
    except Exception:
        return '1.0.0'


def bump_patch(ver):
    """1.0.1 -> 1.0.2；只有两段就补成三段。"""
    parts = ver.split('.')
    while len(parts) < 3:
        parts.append('0')
    try:
        parts[2] = str(int(parts[2]) + 1)
    except Exception:
        parts[2] = '1'
    return '.'.join(parts[:3])


def write_version(ver):
    with open(VERSION_FILE, 'w', encoding='utf-8', newline='\n') as f:
        f.write(ver + '\n')


class Fail(Exception):
    pass


def step(msg):
    print(f'\n=== {msg} ===', flush=True)


def run(argv, cwd=REPO, capture=True, check=True, quiet=False):
    if not quiet:
        print('  $ ' + ' '.join(argv), flush=True)
    p = subprocess.run(argv, cwd=cwd, text=True, encoding='utf-8', errors='replace',
                       stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.STDOUT if capture else None)
    out = (p.stdout or '').strip()
    if out and not quiet:
        for ln in out.splitlines()[:40]:
            print('    ' + ln)
    if check and p.returncode != 0:
        raise Fail(f'命令失败（退出码 {p.returncode}）：{" ".join(argv)}')
    return p.returncode, out


def git_out(*args):
    _rc, out = run(['git', *args], quiet=True)
    return out.strip()


def ensure_identity():
    name = git_out('config', '--get', 'user.name')
    mail = git_out('config', '--get', 'user.email')
    if not name:
        run(['git', 'config', 'user.name', IDENTITY[0]])
        print(f'  补上仓库级 user.name = {IDENTITY[0]}')
    if not mail:
        run(['git', 'config', 'user.email', IDENTITY[1]])
        print(f'  补上仓库级 user.email = {IDENTITY[1]}')


def auto_message(files):
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    head = f'发布 {now}'
    body = '\n'.join(f'- {f}' for f in files[:20])
    if len(files) > 20:
        body += f'\n- ……共 {len(files)} 个文件'
    return f'{head}\n\n{body}\n'


def main():
    ap = argparse.ArgumentParser(description='一键发布')
    ap.add_argument('-m', '--message', default='', help='提交信息')
    ap.add_argument('-F', '--message-file', default='',
                    help='从 UTF-8 文件读提交信息（PowerShell 直接传中文会被 cp936 搞坏）')
    ap.add_argument('--no-upload', action='store_true', help='不上传 Release 资产')
    ap.add_argument('--dry-run', action='store_true', help='只预演')
    ap.add_argument('--version', default='', help='指定版本号，默认自动 +0.0.1')
    ap.add_argument('--no-bump', action='store_true', help='不改版本号，沿用当前 VERSION')
    args = ap.parse_args()

    if args.message_file:
        with open(args.message_file, encoding='utf-8') as f:
            args.message = f.read().strip()
    if not args.message:
        print('  ! 提交信息为空，将由改动文件自动生成')

    if not os.path.isdir(os.path.join(REPO, '.git')):
        raise Fail(f'{REPO} 不是 git 仓库')

    # ---------- 0. 版本号 ----------
    step('0/5 版本号')
    cur = read_version()
    if args.version:
        new = args.version.lstrip('vV')
    elif args.no_bump:
        new = cur
    else:
        new = bump_patch(cur)
    tag = 'v' + new
    changed_ver = new != cur
    print(f'  当前 {cur}  ->  本次 {new}   （标签 {tag}）')
    if args.dry_run:
        print('  （预演不写文件）')
    elif changed_ver:
        write_version(new)
        print('  VERSION 已更新')

    # ---------- 1. 打包 ----------
    step('1/5 打包免安装版 + 单文件 exe')
    if args.dry_run:
        print('  （预演跳过）')
    else:
        run([sys.executable, 'pack_release.py'], cwd=HERE)
        # 单文件 exe：外壳 + 内嵌 payload，客户端只看到一个文件
        run([sys.executable, 'make_single_exe.py'], cwd=HERE)

    zip_cn = os.path.join(DIST, ZIP_CN)
    zip_en = os.path.join(DIST, ZIP_ASCII)
    exe_cn = os.path.join(DIST, EXE_CN)
    exe_en = os.path.join(DIST, EXE_ASCII)
    if not args.dry_run:
        if not os.path.exists(zip_cn):
            raise Fail(f'没找到 {zip_cn}')
        shutil.copy2(zip_cn, zip_en)
        mb = os.path.getsize(zip_cn) / 1024 / 1024
        print(f'  {ZIP_CN}  {mb:.1f} MB')
        if os.path.exists(exe_cn):
            shutil.copy2(exe_cn, exe_en)
            print(f'  {EXE_CN}  {os.path.getsize(exe_cn) / 1024 / 1024:.1f} MB')
        else:
            print('  [!] 没生成单文件 exe（csc 不可用？），只发免安装版')

    # ---------- 2. 提交 ----------
    step('2/5 提交源码')
    changed = [x for x in git_out('status', '--porcelain').splitlines() if x.strip()]
    if not changed:
        print('  没有改动，跳过提交')
    elif args.dry_run:
        print(f'  会提交 {len(changed)} 个文件：')
        for c in changed:
            print('    ' + c)
    else:
        ensure_identity()
        run(['git', 'add', '-A'])
        names = [c[3:].strip().strip('"') for c in changed]
        msg = args.message or auto_message(names)
        tmp = os.path.join(tempfile.gettempdir(), 'zhs-publish-msg.txt')
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(msg)
        run(['git', 'commit', '-F', tmp])
        print(f'  提交了 {len(names)} 个文件')

    # ---------- 3. 推送 ----------
    step('3/5 推送到 GitHub')
    if args.dry_run:
        print('  （预演跳过）')
    else:
        run(['git', 'push', 'origin', 'master'])

    # ---------- 4. 上传资产 ----------
    step('4/5 上传 Release 资产')
    if args.no_upload:
        print('  --no-upload，跳过')
    elif args.dry_run:
        print(f'  会往 {tag} 覆盖上传 {ZIP_ASCII}（标签不存在就先建）')
    else:
        rc, _ = run(['gh', 'release', 'view', tag, '--repo', REPO_SLUG],
                    quiet=True, check=False)
        if rc != 0:
            notes = (args.message.strip() or f'{tag} 免安装包') + \
                    '\n\n解压后双击 `启动.cmd`，不需要装 Python。'
            run(['gh', 'release', 'create', tag, '--repo', REPO_SLUG,
                 '--title', f'{tag} · 免安装版', '--target', 'master',
                 '--notes', notes])
            print(f'  新建 Release {tag}')
        else:
            print(f'  Release {tag} 已存在，覆盖资产')
        assets = [zip_en]
        if os.path.exists(exe_en):
            assets.append(exe_en)
        for a in assets:
            run(['gh', 'release', 'upload', tag, a,
                 '--repo', REPO_SLUG, '--clobber'])
        print(f'  上传了 {len(assets)} 个资产：' +
              '、'.join(os.path.basename(a) for a in assets))

    # ---------- 5. 校验 ----------
    step('5/5 校验')
    if args.dry_run:
        print('  （预演跳过）')
        print('\n预演完成，没有改动任何东西。')
        return 0

    local = git_out('rev-parse', 'HEAD')
    run(['git', 'fetch', 'origin', '--quiet'], quiet=True)
    remote = git_out('rev-parse', 'origin/master')
    same_head = local == remote
    print(f'  版本        v{read_version()}')
    print(f'  本地 HEAD  {local[:12]}')
    print(f'  远端 HEAD  {remote[:12]}  {"一致" if same_head else "不一致 ✗"}')

    import hashlib

    def sha256(p):
        h = hashlib.sha256()
        with open(p, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        return h.hexdigest()

    local_sha = sha256(zip_en) if os.path.exists(zip_en) else ''
    print(f'  本地包 sha256  {local_sha}')

    asset_ok = None
    if not args.no_upload:
        _rc, js = run(['gh', 'api',
                       'repos/Baito-84170/zhihuishu-auto/releases/tags/' + tag],
                      quiet=True, check=False)
        remote_sha = ''
        key = '"digest":"sha256:'
        if key in js:
            remote_sha = js.split(key, 1)[1][:64]
        print(f'  远端包 sha256  {remote_sha or "（没找到 digest）"}')
        asset_ok = bool(remote_sha) and remote_sha == local_sha
        print('  资产一致  ' + ('是' if asset_ok else '否 ✗'))

    ok = same_head and (asset_ok is not False)
    print('\n' + ('发布完成 ✓' if ok else '发布有问题 ✗'))
    return 0 if ok else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Fail as e:
        print(f'\n✗ {e}')
        sys.exit(1)
    except KeyboardInterrupt:
        print('\n已中断')
        sys.exit(130)
