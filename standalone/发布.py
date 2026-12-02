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
ZIP_CN = '智慧树助手-免安装版.zip'
ZIP_ASCII = 'ZHS-Assistant-Portable.zip'
DEFAULT_TAG = 'v1.0.0'
IDENTITY = ('Baito-84170', 'Baito-84170@users.noreply.github.com')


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
    ap.add_argument('--no-upload', action='store_true', help='不上传 Release 资产')
    ap.add_argument('--dry-run', action='store_true', help='只预演')
    ap.add_argument('--tag', default='', help=f'Release 标签，默认 {DEFAULT_TAG}')
    args = ap.parse_args()

    if not os.path.isdir(os.path.join(REPO, '.git')):
        raise Fail(f'{REPO} 不是 git 仓库')

    tag = args.tag or git_out('describe', '--tags', '--abbrev=0') or DEFAULT_TAG

    # ---------- 1. 打包 ----------
    step('1/5 打包免安装版')
    if args.dry_run:
        print('  （预演跳过）')
    else:
        run([sys.executable, 'pack_release.py'], cwd=HERE)

    zip_cn = os.path.join(DIST, ZIP_CN)
    zip_en = os.path.join(DIST, ZIP_ASCII)
    if not args.dry_run:
        if not os.path.exists(zip_cn):
            raise Fail(f'没找到 {zip_cn}')
        shutil.copy2(zip_cn, zip_en)
        mb = os.path.getsize(zip_cn) / 1024 / 1024
        print(f'  {ZIP_CN}  {mb:.1f} MB')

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
        print(f'  会往 {tag} 覆盖上传 {ZIP_ASCII}')
    else:
        run(['gh', 'release', 'upload', tag, zip_en,
             '--repo', 'Baito-84170/zhihuishu-auto', '--clobber'])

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
