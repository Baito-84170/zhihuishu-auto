#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 本地题库服务
--------------------------------------------------------------------------
用途: 手机端 AutoX.js 脚本 / 浏览器用户脚本 通过局域网把题目发过来, 这里返回答案。

启动:
    pip install flask
    python bank-server.py
    # 或指定题库文件与端口
    python bank-server.py --bank bank.json --port 8899

手机访问: http://<你电脑的局域网IP>:8899/query
Windows 查 IP: ipconfig  → IPv4 地址

接口:
    POST /query   {"key":"...","stem":"题干","type":"single","options":["A项","B项"]}
                  → {"answer":"A"} 或 {"answer":null}
    POST /add     {"key":"...","answer":"A"}  → 收录到题库
    GET  /stats   → {"count":N,"hits":M}
    POST /import  上传题库 {"<key>":"A", ...}

题库文件格式 (bank.json):
    {
      "题目归一化文本": "A",
      "另一题的归一化文本": "ABC",
      "判断题示例": "T",
      "填空题示例": "答案1|答案2"
    }
  - 单选: "A"
  - 多选: "ABC"
  - 判断: "T" / "F"
  - 填空: 多个空用 | 分隔

归一化规则与前端脚本完全一致: 去空格/标点/题号, 转小写。
"""

import argparse
import json
import os
import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ───────────────────────── 归一化 (必须和前端一致) ─────────────────────────
PUNCT = re.compile(r'[\s\u00a0，,。.、；;：:！!？?"\'“”‘’（）()【】\[\]〈〉《》<>·—\-_+=/*@#￥$%^&|\\~`]')
LEAD_NO = re.compile(r'^\s*(?:\d+[.、)]|第\s*\d+\s*题)\s*')
EMPTY_PAREN = re.compile(r'[（(]\s*[）)]')


def norm(s: str) -> str:
    s = LEAD_NO.sub('', str(s or ''))
    s = EMPTY_PAREN.sub('', s)
    s = PUNCT.sub('', s)
    return s.lower()


# ───────────────────────── AI 代理 (解决浏览器 CORS + 隐藏 key) ─────────────────────────
# 启动前设置环境变量, 例如:
#   PowerShell:  $env:AI_API_KEY="sk-xxx"; python bank-server.py
#   bash:        AI_API_KEY=sk-xxx python bank-server.py
# 也可用 --ai-key / --ai-base 覆盖
AI_BASE = os.environ.get('AI_BASE', 'https://api.deepseek.com/chat/completions')
AI_KEY = os.environ.get('AI_API_KEY', '')


def proxy_ai(payload: dict) -> dict:
    """把请求原样转发给 OpenAI 兼容接口, 返回解析后的 JSON"""
    if not AI_KEY:
        return {'error': {'message': 'server AI_API_KEY 未设置 (环境变量或 --ai-key)'}}
    try:
        req = urllib.request.Request(
            AI_BASE,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {AI_KEY}',
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'ignore')
        return {'error': {'message': f'upstream HTTP {e.code}: {body[:300]}'}}
    except Exception as e:
        return {'error': {'message': f'proxy failed: {e}'}}


# ───────────────────────── 题库 ─────────────────────────
class Bank:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self.data = {}
        self.hits = 0
        self.queries = 0
        self.load()

    def load(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
                self.data = {norm(k): v for k, v in raw.items()}
                print(f'[bank] 载入 {len(self.data)} 条题库')
            except Exception as e:
                print(f'[bank] 载入失败: {e}')
        else:
            print(f'[bank] {self.path} 不存在, 从空题库开始')

    def save(self):
        with self.lock:
            with open(self.path, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)

    def query(self, key: str, fuzzy_head: int = 24):
        """精确 → 模糊(前 N 字) 两级匹配"""
        self.queries += 1
        k = norm(key)
        if not k:
            return None

        if k in self.data:
            self.hits += 1
            return self.data[k]

        # 模糊: 题干前 24 字相同即认为同题
        if len(k) >= fuzzy_head:
            head = k[:fuzzy_head]
            for bk, v in self.data.items():
                if bk.startswith(head):
                    self.hits += 1
                    return v
        return None

    def add(self, key: str, answer: str):
        k = norm(key)
        if not k:
            return False
        with self.lock:
            self.data[k] = str(answer)
        self.save()
        return True


# ───────────────────────── HTTP ─────────────────────────
class Handler(BaseHTTPRequestHandler):
    bank: Bank = None

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.end_headers()

    def do_GET(self):
        if self.path.startswith('/stats'):
            self._send(200, {'count': len(self.bank.data), 'hits': self.bank.hits, 'queries': self.bank.queries})
        elif self.path == '/' or self.path.startswith('/index'):
            self._send(200, {
                'service': 'zhihuishu-bank',
                'endpoints': ['POST /query', 'POST /add', 'POST /import', 'GET /stats'],
                'count': len(self.bank.data),
            })
        else:
            self._send(404, {'error': 'not found'})

    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(length) if length else b'{}'
            payload = json.loads(raw.decode('utf-8') or '{}')
        except Exception as e:
            self._send(400, {'error': f'bad json: {e}'})
            return

        if self.path.startswith('/ai'):
            result = proxy_ai(payload)
            self._send(200, result)
            try:
                usage = result.get('usage') or {}
                msg = (result.get('choices') or [{}])[0].get('message', {}).get('content', '')
                print(f"[ai] model={payload.get('model', '?')} "
                      f"tokens in={usage.get('prompt_tokens', '?')} out={usage.get('completion_tokens', '?')} "
                      f"-> {str(msg).strip()[:24]!r}")
            except Exception:
                pass

        elif self.path.startswith('/query'):
            key = payload.get('key') or payload.get('stem') or ''
            ans = self.bank.query(key)
            if ans is None and payload.get('stem'):
                ans = self.bank.query(payload['stem'])
            self._send(200, {'answer': ans, 'hit': ans is not None})
            print(f"[query] {'HIT ' + str(ans) if ans else 'MISS      '} | {str(payload.get('stem', ''))[:50]}")

        elif self.path.startswith('/add'):
            key = payload.get('key') or payload.get('stem') or ''
            ans = payload.get('answer')
            if not key or ans is None:
                self._send(400, {'error': 'key and answer required'})
                return
            ok = self.bank.add(key, ans)
            self._send(200, {'ok': ok, 'count': len(self.bank.data)})

        elif self.path.startswith('/import'):
            n = 0
            with self.bank.lock:
                for k, v in payload.items():
                    nk = norm(k)
                    if nk:
                        self.bank.data[nk] = v
                        n += 1
            self.bank.save()
            self._send(200, {'imported': n, 'count': len(self.bank.data)})
            print(f'[import] 新增 {n} 条, 共 {len(self.bank.data)} 条')

        else:
            self._send(404, {'error': 'not found'})

    def log_message(self, fmt, *args):
        pass  # 安静模式


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bank', default='bank.json', help='题库文件路径')
    ap.add_argument('--port', type=int, default=8899, help='监听端口')
    ap.add_argument('--host', default='0.0.0.0', help='监听地址')
    ap.add_argument('--ai-key', default=None, help='AI API Key (覆盖环境变量 AI_API_KEY)')
    ap.add_argument('--ai-base', default=None, help='AI 接口地址 (覆盖环境变量 AI_BASE)')
    args = ap.parse_args()

    global AI_KEY, AI_BASE
    if args.ai_key:
        AI_KEY = args.ai_key
    if args.ai_base:
        AI_BASE = args.ai_base

    Handler.bank = Bank(args.bank)

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print('=' * 58)
    print(f'  题库服务已启动: http://{args.host}:{args.port}')
    print(f'  题库条数: {len(Handler.bank.data)}')
    print('  手机端请用电脑的局域网 IP 访问, 例如:')
    print(f'    http://192.168.1.100:{args.port}/query')
    print('  Ctrl+C 停止')
    print('=' * 58)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
        srv.shutdown()


if __name__ == '__main__':
    main()
