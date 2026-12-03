#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树助手 · 额度中转
================================================================================
一个码 = 固定次数的调用额度。客户端带 `Authorization: Bearer <码>`，
每成功转发一次扣 1 次。扣完返回 402，客户端提示"额度用完"。

为什么按"次数"而不是按 token 计价：
  · 用户算得清：一个知识点 5 题 = 5 次（问 3 次就是 15 次）
  · 作者控得住：服务端硬性 max_tokens 上限，单次成本不可爆
  · 不用对账：没有"这次花了多少钱"的争议

环境变量：
  DEEPSEEK_KEY        必填，上游 key（只存在服务端）
  UPSTREAM            上游地址，默认 https://api.deepseek.com/chat/completions
  LISTEN_HOST/PORT    监听，默认 127.0.0.1:8787
  CODE_DB             额度库路径，默认 ./codes.db
  GLOBAL_DAILY_CAP    全站每天最多转发多少次，默认 3000，0 = 不限（防爆）
  MAX_TOKENS_CAP      单次请求 max_tokens 硬上限，默认 1200
  TIMEOUT             上游超时秒，默认 30

接口：
  GET  /health              健康检查（不需要码）
  GET  /v1/quota            查余额（需要码）
  POST /v1/chat/completions 转发（需要码）

只依赖标准库。
"""
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

KEY = os.environ.get('DEEPSEEK_KEY', '').strip()
UPSTREAM = os.environ.get('UPSTREAM', 'https://api.deepseek.com/chat/completions').strip()
HOST = os.environ.get('LISTEN_HOST', '127.0.0.1').strip()
PORT = int(os.environ.get('LISTEN_PORT', '8787'))
CODE_DB = os.environ.get(
    'CODE_DB', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'codes.db'))
GLOBAL_DAILY_CAP = int(os.environ.get('GLOBAL_DAILY_CAP', '3000'))
MAX_TOKENS_CAP = int(os.environ.get('MAX_TOKENS_CAP', '1200'))
TIMEOUT = float(os.environ.get('TIMEOUT', '30'))

# 作者码：不扣额度、不受日上限限制。
# 只存在服务端环境变量里，客户端包里一个字节都没有 —— 客户端只是把用户
# 打的字当普通额度码发上来，认不认是这里说了算。就算有人把客户端翻个底朝天，
# 也拿不到它。多个用逗号隔开：MASTER_CODES=ZHS-XXXX-YYYY,ZHS-ZZZZ-9999
MASTER_CODES = {c.strip().upper()
                for c in (os.environ.get('MASTER_CODES') or '').split(',')
                if c.strip()}


def is_master(code):
    return bool(MASTER_CODES) and (code or '').strip().upper() in MASTER_CODES


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def _host(url):
    try:
        return urlparse(url).hostname or url
    except Exception:
        return url


# ── 额度库 ────────────────────────────────────────────────────────
class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.executescript('''
            CREATE TABLE IF NOT EXISTS codes(
                code       TEXT PRIMARY KEY,
                total      INTEGER NOT NULL,
                used       INTEGER NOT NULL DEFAULT 0,
                created_at TEXT,
                first_used TEXT,
                last_used  TEXT,
                note       TEXT
            );
            CREATE TABLE IF NOT EXISTS usage_log(
                id    INTEGER PRIMARY KEY AUTOINCREMENT,
                code  TEXT,
                at    TEXT,
                model TEXT,
                ok    INTEGER,
                ms    INTEGER
            );
            CREATE INDEX IF NOT EXISTS ix_usage_at ON usage_log(at);
        ''')
        self.conn.commit()

    def get(self, code):
        with self.lock:
            cur = self.conn.execute(
                'SELECT code, total, used, note FROM codes WHERE code=?', (code,))
            row = cur.fetchone()
        if not row:
            return None
        return {'code': row[0], 'total': row[1], 'used': row[2],
                'left': max(0, row[1] - row[2]), 'note': row[3] or ''}

    def take(self, code):
        """原子扣一次。返回 (ok, info)；ok=False 时 info 里是原因。"""
        with self.lock:
            cur = self.conn.execute(
                'SELECT total, used FROM codes WHERE code=?', (code,))
            row = cur.fetchone()
            if not row:
                return False, {'error': 'invalid_code'}
            total, used = row
            if used >= total:
                return False, {'error': 'quota_exhausted', 'total': total,
                               'used': used, 'left': 0}
            now = time.strftime('%Y-%m-%d %H:%M:%S')
            self.conn.execute(
                'UPDATE codes SET used=used+1, last_used=?, '
                'first_used=COALESCE(first_used, ?) WHERE code=?',
                (now, now, code))
            self.conn.commit()
            return True, {'total': total, 'used': used + 1,
                          'left': max(0, total - used - 1)}

    def note_usage(self, code, model, ok, ms):
        with self.lock:
            self.conn.execute(
                'INSERT INTO usage_log(code, at, model, ok, ms) VALUES(?,?,?,?,?)',
                (code, time.strftime('%Y-%m-%d %H:%M:%S'), model, 1 if ok else 0, ms))
            self.conn.commit()

    def today_count(self):
        today = time.strftime('%Y-%m-%d')
        with self.lock:
            cur = self.conn.execute(
                'SELECT COUNT(*) FROM usage_log WHERE at LIKE ? AND ok=1',
                (today + '%',))
            return cur.fetchone()[0]


STORE = None


# ── HTTP ─────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = 'ZHSRelay/2.0'
    protocol_version = 'HTTP/1.1'

    def _json(self, obj, code=200, extra=None):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _code(self):
        auth = self.headers.get('Authorization') or ''
        if auth.lower().startswith('bearer '):
            return auth[7:].strip()
        return (self.headers.get('X-Relay-Code') or '').strip()

    def do_GET(self):
        path = urlparse(self.path).path.rstrip('/')

        if path in ('/health', '/v1/health'):
            return self._json({'ok': True, 'upstream': _host(UPSTREAM),
                               'today': STORE.today_count(),
                               'daily_cap': GLOBAL_DAILY_CAP})

        if path == '/v1/quota':
            code = self._code()
            if not code:
                return self._json({'error': 'missing_code'}, 401)
            if is_master(code):
                return self._json({'code': code, 'total': -1, 'used': 0,
                                   'left': -1, 'master': True, 'note': '作者'})
            info = STORE.get(code)
            if not info:
                return self._json({'error': 'invalid_code'}, 401)
            return self._json(info)

        return self._json({'error': 'not_found'}, 404)

    def do_POST(self):
        path = urlparse(self.path).path.rstrip('/')
        if path not in ('/v1/chat/completions', '/chat/completions'):
            return self._json({'error': 'not_found'}, 404)

        code = self._code()
        if not code:
            return self._json({
                'error': 'missing_code',
                'hint': '在向导里填额度码，客户端会以 Authorization: Bearer 发出'}, 401)

        master = is_master(code)

        if (not master) and GLOBAL_DAILY_CAP > 0 and \
                STORE.today_count() >= GLOBAL_DAILY_CAP:
            log('全站日上限到了', GLOBAL_DAILY_CAP)
            return self._json({'error': 'global_cap',
                               'hint': '全站今日额度用完，明天再试或用自己的 key'}, 503)

        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 256 * 1024:
            return self._json({'error': 'bad_length'}, 413 if n > 0 else 400)
        raw = self.rfile.read(n)
        try:
            payload = json.loads(raw or b'{}')
        except Exception:
            return self._json({'error': 'bad_json'}, 400)

        # 硬上限：不管客户端要多少，都别让单次成本失控
        try:
            want = int(payload.get('max_tokens') or 0)
        except Exception:
            want = 0
        payload['max_tokens'] = min(want or MAX_TOKENS_CAP, MAX_TOKENS_CAP)
        payload.setdefault('stream', False)

        if master:
            ok, info = True, {'total': -1, 'used': 0, 'left': -1}
        else:
            ok, info = STORE.take(code)
        if not ok:
            if info['error'] == 'invalid_code':
                return self._json({'error': 'invalid_code',
                                   'hint': '额度码无效，检查有没有抄错'}, 401)
            return self._json({'error': 'quota_exhausted',
                               'hint': '这个码的额度用完了，买新码或改用你自己的 key',
                               'left': 0}, 402)

        left = info['left']
        t0 = time.time()
        try:
            req = urllib.request.Request(
                UPSTREAM,
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json',
                         'Authorization': f'Bearer {KEY}'},
                method='POST')
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = r.read()
            ms = int((time.time() - t0) * 1000)
            STORE.note_usage(code, payload.get('model') or '', True, ms)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            # 作者码不报余量：-1 表示无限，客户端显示 ∞
            self.send_header('X-Quota-Left', str(left))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)
            return
        except urllib.error.HTTPError as e:
            ms = int((time.time() - t0) * 1000)
            STORE.note_usage(code, payload.get('model') or '', False, ms)
            body = e.read().decode('utf-8', 'ignore')[:400]
            log('上游 HTTP', e.code, body[:120])
            return self._json({'error': 'upstream', 'status': e.code,
                               'detail': body, 'left': left}, 502,
                              {'X-Quota-Left': str(left)})
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            STORE.note_usage(code, payload.get('model') or '', False, ms)
            log('上游异常', type(e).__name__, str(e)[:120])
            return self._json({'error': 'upstream', 'detail': str(e)[:200],
                               'left': left}, 502, {'X-Quota-Left': str(left)})

    def log_message(self, *a):
        pass


def main():
    global STORE
    if not KEY:
        print('✗ 没设 DEEPSEEK_KEY —— 上游 key 只能在服务端', file=sys.stderr)
        sys.exit(2)
    STORE = Store(CODE_DB)
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    log(f'额度中转已启动 http://{HOST}:{PORT}')
    log(f'  上游: {_host(UPSTREAM)}')
    log(f'  额度库: {CODE_DB}')
    log(f'  单次 max_tokens 上限: {MAX_TOKENS_CAP}')
    log(f'  全站日上限: {GLOBAL_DAILY_CAP if GLOBAL_DAILY_CAP else "不限"}')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log('停止')


if __name__ == '__main__':
    main()
