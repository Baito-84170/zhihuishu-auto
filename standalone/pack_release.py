# -*- coding: utf-8 -*-
"""
出发布包：把最新代码塞进已有的便携目录，再压成 zip。

为什么不重跑 build_portable.py：那会从 Python embeddable 包重新铺一遍运行时，
要 TEMP 里留着 py-embed.zip，还得从本机复制二十来个第三方包，慢且脆。
运行时几个月没变过，只需要更新我们自己那四个文件。

    python pack_release.py
"""
import json
import os
import shutil
import subprocess
import sys
import zipfile

sys.stdout.reconfigure(encoding='utf-8')

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'dist', 'ZHS-Assistant-Portable')
DIST = os.path.join(HERE, 'dist')
ZIP_NAME = '智慧树助手-免安装版'

APP_FILES = ('zhs_desktop.py', 'zhs_web.py', 'zhs_standalone.py', 'webui.html',
             'selfcheck.py', 'VERSION',
             # v1.1.0 起：章节作业全自动 + 成绩页按钮视觉识别
             'zhs_chapters.py', 'zhs_popup_vision.py',
             # 建桌面 / 开始菜单快捷方式
             'make_shortcut.py')
CMD_FILES = ('启动.cmd', '排错启动.cmd', '环境自检.cmd', '建快捷方式.cmd')
# assets 里是识别成绩弹窗按钮用的模板图，缺了视觉识别就废了，必须一起发
ASSET_DIR = 'assets'
JUNK = ('ai_log.jsonl', 'mastery_state.json', 'result_page.txt',
        'config.json.bak', '@AutomationLog.txt', '启动失败.log', 'selfcheck.log',
        'last_error.log', '运行日志.log', '.browser-profile')

README = r"""智慧树助手 · 免安装版
====================================

启动
    双击  启动.cmd          （不弹黑框）
    双击  建快捷方式.cmd    （在桌面和开始菜单建一个「智慧树助手」图标，以后不用进文件夹）
    双击  排错启动.cmd      （起不来时用，会先自检再启动，报错留在窗口里）
    双击  环境自检.cmd      （只检查环境不启动，结果写进 selfcheck.log）

    另一个下载是**单文件 exe**（智慧树助手.exe）：只有一个文件，
    双击就用，不用解压。第一次启动会花十几秒准备运行环境，
    之后和这个文件夹版一样快。

    runtime\\ 里是内置的 Python，不用另装任何东西。
    Win10/11 自带 WebView2，界面就是用它的。

打不开 / 闪一下就没了
    程序自己崩的时候会弹一个提示框，并把原因写进同目录的  启动失败.log。
    按这个顺序排查：
      1. 环境自检.cmd —— 哪一项标 FAIL 就是哪一项缺
      2. 排错启动.cmd —— 完整 traceback 直接显示在窗口里
      3. 把 启动失败.log / selfcheck.log 发给作者
    最常见的两个坑：
      · WebView2 没装（精简系统/没装过 Edge）→ 微软官网下「常青独立安装程序 x64」
      · VC++ 2015-2022 x64 运行库缺失 → 装完重启

    如果还是起不来，程序会自己往下退，不用手动折腾：
      · 先试 Edge 的独立窗口（一样是干净小窗，置顶也能用）
      · 再不行就用默认浏览器打开，功能一个不少，只是没有置顶

第一次启动会问 AI 走哪条路
    · 用我自己的 API key —— 免费。去 platform.deepseek.com 注册，
      充 10 块够做上千道。key 只写在本机 config.json 里，不会上传。
    · 买额度码 —— 5 元 / 300 次。扫码付款后把截图发给作者换一个
      ZHS-XXXX-XXXX 的码，填进去就能用。

    两种方式功能完全一样，区别只是模型的账算谁的。
    以后想换：点界面底栏的「重新配置 AI」。

怎么用
    1. 浏览器打开智慧树的题目页（考试 / 作业 / 掌握度都行）
    2. 点「扫描」—— 只读页面，不动鼠标，先确认识别对不对
    3. 点「干跑」—— 算一遍计划给你看，还是不答题
    4. 确认识别没问题，再点「开始」

    跑起来别去点别的窗口。要停：
      · 界面上的「终止」按钮
      · Esc 键
      · 把鼠标停在屏幕左上角 0.6 秒（按住不放才算，路过不算）

三种模式
    常规考试      一场考试/作业，逐屏答题、翻页，最后一题自动提交
    知识点掌握度  掌握度页面上的一堆方框，每个是一份独立小测。
                  程序滚到每个方框跟前、悬浮读百分比，不是 100% 就地重做，
                  一趟跑完。
    章节作业全自动 逐章打开 → 作答 → 保存 → 提交 → 处理成绩弹窗 → 返回列表
                  → 滚列表找下一个「未提交」章节，一直做下去。
                  运行期间会自动取消助手置顶，避免挡住题目。

必须知道的限制
    · 只支持 Windows
    · 浏览器窗口必须看得见，不能最小化、不能被别的窗口盖住
    · 题目页必须是当前激活的那个标签页
    · 只做客观题（单选/多选/判断），不支持作文和简答题
    · 页面冒出验证码时会停手，交给人点
    · 章节模式依赖 assets/ 里的两张按钮模板图，别删

文件
    config.default.json   出厂默认配置（只读，升级会覆盖它，别在这里填 key）
    bank.json             题库，做过一遍会慢慢攒起来

  你的设置（API key / 额度码）保存在：
    %LOCALAPPDATA%\ZHS-Assistant\config.json

  **升级时整个文件夹覆盖解压也不会丢配置** —— 配置不在这个目录里。
  想重来一遍首次向导：删掉上面那个 config.json 即可。

  如果你是第一次用（还没有那个文件），程序会自动按出厂默认创建。
"""


def read_version():
    try:
        with open(os.path.join(HERE, 'VERSION'), encoding='utf-8') as f:
            return f.read().strip() or '0.0.0'
    except Exception:
        return '0.0.0'


def main():
    if not os.path.isdir(OUT):
        print(f'✗ 找不到 {OUT}\n  先跑一次 build_portable.py 把运行时铺好')
        return 1
    if not os.path.exists(os.path.join(OUT, 'runtime', 'pythonw.exe')):
        print('✗ runtime\\pythonw.exe 不在，这个目录不完整')
        return 1

    print('=== 更新程序文件 ===')
    for f in APP_FILES:
        src = os.path.join(HERE, f)
        if not os.path.exists(src):
            print(f'✗ 缺 {f}')
            return 1
        shutil.copy2(src, os.path.join(OUT, f))
        print(f'  {f:<20} {os.path.getsize(src)/1024:>8.1f} KB')

    print('=== 更新启动脚本 ===')
    for f in CMD_FILES:
        src = os.path.join(HERE, f)
        if not os.path.exists(src):
            print(f'✗ 缺 {f}')
            return 1
        with open(src, encoding='ascii') as fh:
            body = fh.read()
        with open(os.path.join(OUT, f), 'w', encoding='ascii', newline='\r\n') as fh:
            fh.write(body)
        print(f'  {f:<20} {len(body):>8} 字符')

    print('=== 更新识别模板 ===')
    src_assets = os.path.join(HERE, ASSET_DIR)
    if os.path.isdir(src_assets):
        dst_assets = os.path.join(OUT, ASSET_DIR)
        os.makedirs(dst_assets, exist_ok=True)
        n = 0
        for name in sorted(os.listdir(src_assets)):
            sp = os.path.join(src_assets, name)
            if os.path.isfile(sp):
                shutil.copy2(sp, os.path.join(dst_assets, name))
                n += 1
        print(f'  {ASSET_DIR}/ {n} 个文件')
    else:
        print(f'  ⚠ 没有 {ASSET_DIR}/ —— 成绩页视觉识别会失效')

    print('=== 写出厂配置（不带任何 key）===')
    # 关键：包里**只放 config.default.json，不放 config.json**。
    # 以前直接写 config.json，用户升级时解压覆盖就把自己的 API key 顶掉了，
    # 每次更新都得重新填一遍。现在真正的用户配置在
    # %LOCALAPPDATA%\ZHS-Assistant\config.json，升级碰不到。
    tpl_src = os.path.join(HERE, 'config.template.json')
    with open(tpl_src, encoding='utf-8') as f:
        cfg = json.load(f)
    ai = cfg.get('ai') or {}
    ai['api_key'] = ''
    ai['relay_code'] = ''
    ai['mode'] = ''
    cfg['ai'] = ai
    print(f'  config.default.json: mode={ai.get("mode")!r} api_key={ai.get("api_key")!r} '
          f'relay_code={ai.get("relay_code")!r}')
    if ai.get('api_key') or ai.get('relay_code'):
        print('  ✗ 模板里居然有凭据，停下')
        return 1
    with open(os.path.join(OUT, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    # 老版本留下的 config.json 不能进包
    stale = os.path.join(OUT, 'config.json')
    if os.path.exists(stale):
        os.remove(stale)
        print('  已移除 dist 里的 config.json（不该进包）')

    # 题库也不进包：用户攒的 bank.json 在 %LOCALAPPDATA%，
    # 包里放一个空的会把升级前攒的东西顶掉。
    stale_bank = os.path.join(OUT, 'bank.json')
    if os.path.exists(stale_bank):
        os.remove(stale_bank)
        print('  已移除 dist 里的 bank.json（不该进包）')

    ver = read_version()
    with open(os.path.join(OUT, '使用说明.txt'), 'w', encoding='utf-8-sig') as f:
        f.write(f'v{ver}\n' + README)

    # ---------- 关键闸门：包里的依赖必须真的在包里 ----------
    # 之前这里没有检查，clr.py / cffi 漏打包，本地因为能读到
    # %APPDATA%\Python\...\site-packages 所以"一切正常"，
    # 换台干净机器就直接 ModuleNotFoundError。现在不过就出不了包。
    print('=== 包完整性闸门（禁用用户 site-packages）===')
    py = os.path.join(OUT, 'runtime', 'python.exe')
    env = dict(os.environ)
    env['PYTHONNOUSERSITE'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env.pop('PYTHONPATH', None)
    p = subprocess.run([py, os.path.join(OUT, 'selfcheck.py'), '--package-only'],
                       cwd=OUT, env=env, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    tail = [ln for ln in (p.stdout or '').splitlines() if '[FAIL]' in ln or '结论' in ln]
    for ln in tail:
        print('  ' + ln.strip())
    if p.returncode != 0:
        print('  ✗ 包不完整，停下。完整输出：')
        print(p.stdout or '')
        print(p.stderr or '')
        return 1
    print('  ✓ 依赖全部来自包内')

    print('=== 清掉不该发出去的东西 ===')
    removed = []
    for name in JUNK:
        p = os.path.join(OUT, name)
        if not os.path.exists(p):
            continue
        try:
            if os.path.isdir(p):
                # .browser-profile 是目录（几百 MB 的 Edge 配置），得整棵删
                shutil.rmtree(p, ignore_errors=True)
            else:
                os.remove(p)
            removed.append(name)
        except Exception as e:
            # 被占用时也不要让打包失败，记一笔继续 —— 最后还有 zip 自检兜底
            print(f'  ⚠ 删不掉 {name}: {e}')
    for root, dirs, _files in os.walk(OUT):
        if '__pycache__' in dirs:
            shutil.rmtree(os.path.join(root, '__pycache__'), ignore_errors=True)
            removed.append(os.path.relpath(os.path.join(root, '__pycache__'), OUT))
            dirs.remove('__pycache__')
    print('  清掉:', removed or '（无）')

    print('=== 打包 ===')
    zip_path = os.path.join(DIST, ZIP_NAME)
    if os.path.exists(zip_path + '.zip'):
        os.remove(zip_path + '.zip')
    final = zip_path + '.zip'
    # 不用 shutil.make_archive：它会把 .browser-profile 里的 lockfile 一起塞进去，
    # 而那个文件常被正在跑的 Edge 占着，直接 PermissionError 打包失败。
    # 自己走一遍，遇到不该发的目录整棵跳过。
    skip_dirs = set(JUNK) | {'__pycache__'}
    total = 0
    with zipfile.ZipFile(final, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, dirs, files in os.walk(OUT):
            rel_root = os.path.relpath(root, OUT)
            # 原地改 dirs，os.walk 就不会往里走
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for name in files:
                if name.endswith('.pyc'):
                    continue
                full = os.path.join(root, name)
                if rel_root == '.':
                    arc = os.path.join(os.path.basename(OUT), name)
                else:
                    arc = os.path.join(os.path.basename(OUT), rel_root, name)
                try:
                    z.write(full, arc.replace('\\', '/'))
                    total += 1
                except PermissionError:
                    print(f'  ⚠ 跳过被占用的文件: {arc}')
    print(f'  写入 {total} 个文件')

    print('=== 自检 ===')
    import re
    KEY_RE = re.compile(r'sk-[A-Za-z0-9]{20,}')     # 真 key 的形状，别拿裸 'sk-' 当条件
    with zipfile.ZipFile(final) as z:
        names = z.namelist()
        bad = [n for n in names
               if os.path.basename(n) in JUNK or n.endswith('.pyc')]
        leaks = []
        for n in names:
            if not n.lower().endswith(('.json', '.py', '.html', '.txt', '.cmd', '.js')):
                continue
            try:
                data = z.read(n).decode('utf-8', 'ignore')
            except Exception:
                continue
            for m in KEY_RE.finditer(data):
                leaks.append((n, m.group(0)))
    print(f'  文件数: {len(names)}')
    print(f'  体积  : {os.path.getsize(final)/1024/1024:.1f} MB')
    print(f'  垃圾文件: {bad or "无"}')
    if leaks:
        print('  ✗ 发现疑似 key:')
        for n, s in leaks:
            print(f'      {n}: {s}')
        return 1
    print('  ✓ 没有任何 sk- 开头的字符串')
    print(f'\n可以发出去的文件：\n  {final}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
