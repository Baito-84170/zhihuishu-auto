# -*- coding: utf-8 -*-
"""配置/题库位置与升级保护。

**这个文件最要紧的一条**：升级覆盖解压不能丢 API key。
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import zhs_standalone as Z  # noqa: E402

N = 0
FAIL = 0


def ok(cond, label):
    global N, FAIL
    N += 1
    if cond:
        print(f'  [OK] {label}')
    else:
        FAIL += 1
        print(f'  [XX] {label}')


# ══════════════════════════════════════════════════════════
print('\n[1] 老用户：程序目录已有 config.json → 原地继续用')
# ══════════════════════════════════════════════════════════
_real_app = Z.app_dir
_real_udd = Z.user_data_dir
_d = tempfile.mkdtemp()
_data = tempfile.mkdtemp()
Z.app_dir = lambda: _d
Z.user_data_dir = lambda: os.path.join(_data, 'ZHS-Assistant')
try:
    old = os.path.join(_d, 'config.json')
    with open(old, 'w', encoding='utf-8') as f:
        json.dump({'ai': {'api_key': 'sk-keep-me', 'mode': 'self'}}, f)

    p = Z.user_config_path()
    ok(p == old, '路径仍是程序目录里的那个')
    ok('sk-keep-me' in open(p, encoding='utf-8').read(), 'key 读得到')
    ok(Z.resolve_side_file('config.json') == old, 'resolve_side_file 也指向它')

    # ══════════════════════════════════════════════════════
    print('\n[2] 升级覆盖解压：程序目录被换掉，配置还在用户数据目录')
    # ══════════════════════════════════════════════════════
    # 模拟"新装的包"：程序目录里只有 config.default.json，没有 config.json
    os.remove(old)
    with open(os.path.join(_d, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'ai': {'api_key': '', 'mode': ''}, 'mode': 'exam'}, f)

    p2 = Z.user_config_path()
    ok(p2 != old, '新装之后配置不在程序目录')
    ok('ZHS-Assistant' in p2, '配置落在用户数据目录')

    # 用户在这里填 key（模拟）
    os.makedirs(os.path.dirname(p2), exist_ok=True)
    with open(p2, 'w', encoding='utf-8') as f:
        json.dump({'ai': {'api_key': 'sk-user-key', 'mode': 'self'}}, f)

    # ══════════════════════════════════════════════════════
    print('\n[3] 再一次升级：用户配置仍然完好')
    # ══════════════════════════════════════════════════════
    with open(os.path.join(_d, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'ai': {'api_key': '', 'mode': ''}, 'mode': 'scroll'}, f)
    p3 = Z.user_config_path()
    ok(p3 == p2, '路径没变')
    saved = json.load(open(p3, encoding='utf-8'))
    ok(saved['ai']['api_key'] == 'sk-user-key', 'API key 还在（这是重点）')
    ok(saved['ai']['mode'] == 'self', 'AI 模式还在')

    # ══════════════════════════════════════════════════════
    print('\n[4] 首次运行：自动按出厂默认创建配置，且不带凭据')
    # ══════════════════════════════════════════════════════
    os.remove(p3)
    with open(os.path.join(_d, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'ai': {'api_key': 'sk-LEAKED', 'relay_code': 'ZHS-AAAA-1111',
                          'mode': 'author'}, 'mode': 'exam'}, f)
    made = Z.ensure_user_config()
    ok(made == p2, '创建在用户数据目录')
    ok(os.path.exists(made), '文件确实创建了')
    data = json.load(open(made, encoding='utf-8'))
    ok(data['ai']['api_key'] == '', '出厂模板里的 key 不会带进来')
    ok(data['ai']['relay_code'] == '', '出厂模板里的额度码不会带进来')
    ok(data['mode'] == 'exam', '其它默认值照抄')

    # ══════════════════════════════════════════════════════
    print('\n[5] 题库同样不被覆盖')
    # ══════════════════════════════════════════════════════
    bp = Z.resolve_side_file('bank.json')
    ok('ZHS-Assistant' in bp, '新装时 bank.json 落在用户数据目录')
    os.makedirs(os.path.dirname(bp), exist_ok=True)
    with open(bp, 'w', encoding='utf-8') as f:
        json.dump({'某道题的题干内容': 'B'}, f, ensure_ascii=False)
    ok(Z.resolve_side_file('bank.json') == bp, '再次解析还是同一个位置')
    bank = json.load(open(bp, encoding='utf-8'))
    ok(list(bank.values()) == ['B'], '题库内容没被动过')

    # 老用户：程序目录已有 bank.json → 继续用它
    lb = os.path.join(_d, 'bank.json')
    with open(lb, 'w', encoding='utf-8') as f:
        json.dump({'老题库': 'A'}, f, ensure_ascii=False)
    ok(Z.resolve_side_file('bank.json') == lb, '老位置有题库时优先用它')
finally:
    Z.app_dir = _real_app
    Z.user_data_dir = _real_udd
    shutil.rmtree(_d, ignore_errors=True)
    shutil.rmtree(_data, ignore_errors=True)


# ══════════════════════════════════════════════════════════
print('\n[6] 打包脚本：包里不带 config.json / bank.json')
# ══════════════════════════════════════════════════════════
_pk = open(os.path.join(HERE, 'pack_release.py'), encoding='utf-8').read()
ok("'config.default.json'" in _pk or 'config.default.json' in _pk,
   '打包写出厂配置叫 config.default.json')
ok("os.remove(stale)" in _pk, '会移除 dist 里遗留的 config.json')
ok("os.remove(stale_bank)" in _pk, '会移除 dist 里遗留的 bank.json')
ok('README = r"""' in _pk, 'README 用原始字符串（避免 \\Z 转义警告）')
ok('LOCALAPPDATA' in _pk, '说明里写了新的配置位置')

print('\n[7] load_config 会自动创建配置（顺序不能反）')
# ══════════════════════════════════════════════════════════
_d2 = tempfile.mkdtemp()
_data2 = tempfile.mkdtemp()
Z.app_dir = lambda: _d2
Z.user_data_dir = lambda: os.path.join(_data2, 'ZHS-Assistant')
try:
    with open(os.path.join(_d2, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'mode': 'scroll', 'ai': {'api_key': '', 'mode': ''}}, f)
    # 传**绝对路径**（Console 就是这么传的），以前这种传法不会触发创建
    target = os.path.join(_data2, 'ZHS-Assistant', 'config.json')
    ok(not os.path.exists(target), '开始前文件不存在')
    cfg = Z.load_config(target)
    ok(os.path.exists(target), 'load_config 之后文件被创建了')
    ok(cfg.get('mode') == 'scroll', '读到的配置来自出厂默认')
finally:
    Z.app_dir = _real_app
    Z.user_data_dir = _real_udd
    shutil.rmtree(_d2, ignore_errors=True)
    shutil.rmtree(_data2, ignore_errors=True)

# 源码目录只有 config.template.json，也要认
ok(Z.default_config_path().endswith('.json'), '能找到出厂模板')
_has_tpl = os.path.exists(os.path.join(HERE, 'config.template.json'))
_src = open(os.path.join(HERE, 'zhs_standalone.py'), encoding='utf-8').read()
ok(_has_tpl and "'config.template.json'" in _src,
   '源码目录的 config.template.json 也能当出厂模板')

print('\n[8] 端到端：升级换掉整个程序目录，key 还在')
# ══════════════════════════════════════════════════════════
_d3 = tempfile.mkdtemp()
_data3 = tempfile.mkdtemp()
Z.app_dir = lambda: _d3
Z.user_data_dir = lambda: os.path.join(_data3, 'ZHS-Assistant')
try:
    # 装 v1：只有出厂配置
    with open(os.path.join(_d3, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'mode': 'exam', 'ai': {'api_key': '', 'mode': ''}}, f)
    cfg1 = Z.load_config('config.json')
    ok(cfg1.get('mode') == 'exam', 'v1 读到出厂默认')

    # 用户填 key（程序写的就是这个文件）
    target = Z.resolve_side_file('config.json')
    data = json.load(open(target, encoding='utf-8'))
    data['ai']['api_key'] = 'sk-precious'
    data['ai']['mode'] = 'self'
    with open(target, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)

    # 升级：把整个程序目录换掉（模拟覆盖解压）
    shutil.rmtree(_d3)
    os.makedirs(_d3)
    with open(os.path.join(_d3, 'config.default.json'), 'w', encoding='utf-8') as f:
        json.dump({'mode': 'scroll', 'ai': {'api_key': '', 'mode': ''}}, f)

    cfg2 = Z.load_config('config.json')
    ok(cfg2['ai'].get('api_key') == 'sk-precious', '升级后 API key 还在（核心断言）')
    ok(cfg2['ai'].get('mode') == 'self', 'AI 模式还在')
    ok(cfg2.get('mode') == 'exam', '用户改过的其它设置也保留')
finally:
    Z.app_dir = _real_app
    Z.user_data_dir = _real_udd
    shutil.rmtree(_d3, ignore_errors=True)
    shutil.rmtree(_data3, ignore_errors=True)

print('\n' + '=' * 52)
print(f'通过 {N - FAIL} / 失败 {FAIL} / 共 {N}')
print('=' * 52)
sys.exit(0 if FAIL == 0 else 1)
