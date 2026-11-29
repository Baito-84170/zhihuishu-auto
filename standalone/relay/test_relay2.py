# -*- coding: utf-8 -*-
"""
额度中转的端到端自测（起真服务 + 真上游，但只花 2~3 次调用）。

    python test_relay2.py

会读 ../config.json 里的 ai.api_key 作为上游 key。
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
PASS = FAIL = 0


def eq(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f'  \033[32m✓\033[0m {name}')
    else:
        FAIL += 1
        print(f'  \033[31m✗\033[0m {name}\n      期望 {want}\n      实际 {got}')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


def req(url, code=None, body=None, timeout=40):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method='POST' if data else 'GET')
    if data:
        r.add_header('Content-Type', 'application/json')
    if code:
        r.add_header('Authorization', f'Bearer {code}')
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode()), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode()), dict(e.headers)


cfg_path = os.path.join(os.path.dirname(HERE), 'config.json')
key = ''
try:
    with open(cfg_path, encoding='utf-8') as f:
        key = (json.load(f).get('ai') or {}).get('api_key') or ''
except Exception:
    pass
if not key:
    print('没拿到上游 key，跳过真上游测试')
    sys.exit(1)

db = os.path.join(tempfile.mkdtemp(), 'codes.db')
port = free_port()
env = dict(os.environ)
env.update({
    'DEEPSEEK_KEY': key,
    'CODE_DB': db,
    'LISTEN_HOST': '127.0.0.1',
    'LISTEN_PORT': str(port),
    'GLOBAL_DAILY_CAP': '50',
    'MAX_TOKENS_CAP': '64',
})
base = f'http://127.0.0.1:{port}'

proc = subprocess.Popen([sys.executable, os.path.join(HERE, 'serve.py')],
                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(40):
        try:
            st, js, _ = req(base + '/health')
            if st == 200:
                break
        except Exception:
            pass
        time.sleep(0.25)

    print('\n[1] 健康检查')
    st, js, _ = req(base + '/health')
    eq('health 200', st, 200)
    eq('报告 ok', js.get('ok'), True)
    eq('带上了日上限', js.get('daily_cap'), 50)

    print('\n[2] 生成码')
    out = subprocess.run([sys.executable, os.path.join(HERE, 'codes.py'),
                          'gen', '2', '2', '--note', 'test'],
                         env=dict(os.environ, CODE_DB=db),
                         capture_output=True, text=True, encoding='utf-8')
    codes = [ln.strip() for ln in out.stdout.splitlines() if ln.strip().startswith('ZHS-')]
    eq('生成了 2 个', len(codes), 2)
    eq('格式 ZHS-XXXX-XXXX',
       (len(codes[0]), codes[0][3], codes[0][8]), (13, '-', '-'))
    c1, c2 = codes[0], codes[1]

    print('\n[3] 鉴权')
    eq('没带码 → 401', req(base + '/v1/chat/completions', body={'model': 'x'})[0], 401)
    eq('乱码 → 401', req(base + '/v1/quota', code='ZHS-0000-0000')[0], 401)
    st, js, _ = req(base + '/v1/quota', code=c1)
    eq('有效码 → 200', st, 200)
    eq('余量 = 2', js.get('left'), 2)

    print('\n[4] 真转发一次（会真花一次调用）')
    body = {'model': 'deepseek-chat', 'stream': False,
            'messages': [{'role': 'user', 'content': '只输出字母 OK'}],
            'max_tokens': 8}
    st, js, hd = req(base + '/v1/chat/completions', code=c1, body=body)
    eq('转发 200', st, 200)
    eq('拿到 choices', bool(js.get('choices')), True)
    eq('响应头带余量 1', hd.get('X-Quota-Left'), '1')
    eq('余额确实扣了', req(base + '/v1/quota', code=c1)[1].get('left'), 1)

    print('\n[5] 用光额度')
    st, _, hd = req(base + '/v1/chat/completions', code=c1, body=body)
    eq('第二次 200', st, 200)
    eq('余量 0', req(base + '/v1/quota', code=c1)[1].get('left'), 0)
    st, js, _ = req(base + '/v1/chat/completions', code=c1, body=body)
    eq('第三次 → 402', st, 402)
    eq('错误码 quota_exhausted', js.get('error'), 'quota_exhausted')
    eq('另一个码不受影响', req(base + '/v1/quota', code=c2)[1].get('left'), 2)

    print('\n[6] max_tokens 被服务端封顶')
    body2 = dict(body)
    body2['max_tokens'] = 99999
    st, _, _ = req(base + '/v1/chat/completions', code=c2, body=body2)
    eq('超上限也照常 200', st, 200)

    print('\n[7] 管理命令')
    out = subprocess.run([sys.executable, os.path.join(HERE, 'codes.py'), 'stats'],
                         env=dict(os.environ, CODE_DB=db),
                         capture_output=True, text=True, encoding='utf-8')
    eq('stats 跑得动', '今天成功转发' in out.stdout, True)
    out = subprocess.run([sys.executable, os.path.join(HERE, 'codes.py'),
                          'revoke', c2],
                         env=dict(os.environ, CODE_DB=db),
                         capture_output=True, text=True, encoding='utf-8')
    eq('revoke 成功', '已作废' in out.stdout, True)
    eq('作废后余量 0', req(base + '/v1/quota', code=c2)[1].get('left'), 0)

finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except Exception:
        proc.kill()

print('\n' + '=' * 46)
print(f'通过 {PASS} / 失败 {FAIL} / 共 {PASS + FAIL}')
print('=' * 46)
sys.exit(0 if FAIL == 0 else 1)
