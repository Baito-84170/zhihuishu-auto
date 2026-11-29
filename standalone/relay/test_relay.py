#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中转服务自测：起一个 mock 上游 + 真实的 relay，验证整条链路。
不花钱、不碰真 key。

    python relay/test_relay.py
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PASS = FAIL = 0
REAL_KEY = 'sk-TESTKEY-0123456789abcdef'
TOKEN = 'tok-for-sponsors'


def eq(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f'  \033[32m✓\033[0m {name}')
    else:
        FAIL += 1
        print(f'  \033[31m✗\033[0m {name}\n      期望 {want!r}\n      实际 {got!r}')


def free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ── mock 上游 ────────────────────────────────────────────────
class Upstream(BaseHTTPRequestHandler):
    seen_auth = []
    seen_body = []
    protocol_version = 'HTTP/1.1'

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        Upstream.seen_auth.append(self.headers.get('Authorization'))
        Upstream.seen_body.append(body)
        out = json.dumps({
            'choices': [{'message': {'content': '先分析一下。\nANSWER: B'}}]
        }).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def post(url, payload, headers=None, timeout=10):
    data = json.dumps(payload).encode()
    h = {'Content-Type': 'application/json'}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b'{}')
        except Exception:
            return e.code, {}


def main():
    up_port = free_port()
    relay_port = free_port()

    up = ThreadingHTTPServer(('127.0.0.1', up_port), Upstream)
    up.daemon_threads = True
    threading.Thread(target=up.serve_forever, daemon=True).start()
    print(f'mock 上游: 127.0.0.1:{up_port}')

    env = dict(os.environ)
    env.update({
        'DEEPSEEK_KEY': REAL_KEY,
        'UPSTREAM': f'http://127.0.0.1:{up_port}/v1/chat/completions',
        'LISTEN_HOST': '127.0.0.1',
        'LISTEN_PORT': str(relay_port),
        'RELAY_TOKEN': TOKEN,
        'DAILY_LIMIT': '3',
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONUTF8': '1',
    })
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, 'serve.py')],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0,
    )
    print(f'relay 启动中: 127.0.0.1:{relay_port}')

    base = f'http://127.0.0.1:{relay_port}'
    msg = {'messages': [{'role': 'user', 'content': '题干…'}],
           'model': 'deepseek-chat', 'max_tokens': 32, 'temperature': 0}

    # 等端口起来
    for _ in range(50):
        try:
            with urllib.request.urlopen(f'{base}/health', timeout=1) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.1)
    else:
        print('relay 没起来')
        try:
            print(proc.stdout.read().decode('utf-8', 'ignore'))
        finally:
            proc.kill()
        return 1

    print()

    # ── 1. 健康检查 ──
    with urllib.request.urlopen(f'{base}/health', timeout=3) as r:
        health = json.loads(r.read())
    eq('health 返回 ok', health.get('ok'), True)

    # ── 2. 没有 token 被拒 ──
    code, body = post(f'{base}/v1/chat/completions', msg)
    eq('无 token → 401', code, 401)
    eq('无 token 时不打上游', len(Upstream.seen_auth), 0)

    # ── 3. query 带 token 正常转发 ──
    code, body = post(f'{base}/v1/chat/completions?t={TOKEN}', msg)
    eq('query token → 200', code, 200)
    eq('响应透传（ANSWER 在）', 'ANSWER' in json.dumps(body, ensure_ascii=False), True)
    eq('上游收到了真实 key', Upstream.seen_auth[-1], f'Bearer {REAL_KEY}')

    # ── 4. 客户端自带 key 会被忽略，仍用服务端 key ──
    code, _ = post(f'{base}/v1/chat/completions?t={TOKEN}', msg,
                   headers={'Authorization': 'Bearer sk-CLIENT-FAKE'})
    eq('客户端乱带的 key 被忽略', Upstream.seen_auth[-1], f'Bearer {REAL_KEY}')

    # ── 5. header 方式带 token 也行 ──
    code, _ = post(f'{base}/v1/chat/completions', msg,
                   headers={'X-Relay-Token': TOKEN})
    eq('X-Relay-Token 头 → 200', code, 200)

    # ── 6. 每日额度（已用 3 次：3/4/5 三步各一次） ──
    left_before = 3 - len(Upstream.seen_auth)
    code, body = post(f'{base}/v1/chat/completions?t={TOKEN}', msg)
    eq('额度用完 → 429', code, 429)
    eq('429 时不再打上游', len(Upstream.seen_auth), 3)

    # ── 7. 端到端：走程序自己的 ai_endpoint + Solver ──
    print('\n[7] 端到端：程序 author 模式经中转拿答案')
    import zhs_standalone as core
    cfg = {
        'ai': {
            'enabled': True,
            'mode': 'author',
            'api_key': '',
            'relay_url': f'{base}/v1/chat/completions?t={TOKEN}',
            'model': 'deepseek-chat',
            'timeout': 10,
            'reasoning': False,
            'samples': 1,
            'sample_temperature': 0,
        },
        'bank_path': 'nope.json',
        'interval_ms': 100,
    }
    url, key, model = core.ai_endpoint(cfg)
    eq('author 模式客户端 key 为空', key, '')
    eq('needs_ai_setup 为 False', core.needs_ai_setup(cfg), False)

    # 额度已满，临时调高再测一次
    env2 = dict(env)
    proc.kill()
    proc.wait(timeout=5)
    Upstream.seen_auth.clear()

    env2['DAILY_LIMIT'] = '0'
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, 'serve.py')],
        env=env2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0,
    )
    for _ in range(50):
        try:
            with urllib.request.urlopen(f'{base}/health', timeout=1):
                break
        except Exception:
            time.sleep(0.1)

    solver = core.Solver(cfg, log=lambda *a: None)
    q = {
        'stem': '下列说法正确的是（ ）。',
        'key': core.norm('下列说法正确的是（ ）。'),
        'type': 'single',
        'options': [
            {'letter': 'A', 'label': '错误选项', 'cx': 0, 'cy': 0},
            {'letter': 'B', 'label': '正确选项', 'cx': 0, 'cy': 0},
        ],
        'top': 0,
    }
    ans, how = solver.solve(q)
    eq('经中转拿到答案 B', ans, 'B')
    eq('来源标记为 AI', how, 'AI')
    eq('中转注入了真实 key', Upstream.seen_auth[-1], f'Bearer {REAL_KEY}')

    proc.kill()
    proc.wait(timeout=5)
    up.shutdown()

    print()
    print('=' * 52)
    print(f'通过 {PASS} / 失败 {FAIL} / 共 {PASS + FAIL}')
    print('=' * 52)
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
