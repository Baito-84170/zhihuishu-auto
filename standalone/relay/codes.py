#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
额度码管理（离线跑，跟 serve.py 共用同一个 codes.db）
================================================================================
  python codes.py gen 10 300 --note 首发       生成 10 个码，每个 300 次
  python codes.py list                         看看所有码和余量
  python codes.py add ZHS-ABCD-EFGH 300        手动补一个码 / 给已有码加额度
  python codes.py revoke ZHS-ABCD-EFGH         作废（used 直接顶到 total）
  python codes.py stats                        今天用了多少次

码的字母表去掉了 0/O/1/I/L —— 手抄、微信转发不会认错。
只依赖标准库。
"""
import os
import sqlite3
import secrets
import string
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DB = os.environ.get('CODE_DB', os.path.join(HERE, 'codes.db'))

try:
    # Windows 控制台默认 GBK，被 subprocess 以 utf-8 收集时会炸
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'


def connect():
    conn = sqlite3.connect(CODE_DB)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS codes(
            code TEXT PRIMARY KEY, total INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0, created_at TEXT,
            first_used TEXT, last_used TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS usage_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, at TEXT,
            model TEXT, ok INTEGER, ms INTEGER);
    ''')
    conn.commit()
    return conn


def make_code():
    g = lambda: ''.join(secrets.choice(ALPHABET) for _ in range(4))
    return f'ZHS-{g()}-{g()}'


def cmd_gen(conn, count, quota, note):
    out = []
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    for _ in range(count):
        for _try in range(50):
            code = make_code()
            try:
                conn.execute(
                    'INSERT INTO codes(code,total,used,created_at,note) VALUES(?,?,0,?,?)',
                    (code, quota, now, note))
                out.append(code)
                break
            except sqlite3.IntegrityError:
                continue
    conn.commit()
    print(f'生成了 {len(out)} 个码，每个 {quota} 次：')
    for c in out:
        print('  ' + c)
    return out


def cmd_list(conn, only_unused=False):
    sql = 'SELECT code,total,used,note,first_used,last_used FROM codes'
    if only_unused:
        sql += ' WHERE used=0'
    sql += ' ORDER BY created_at'
    rows = conn.execute(sql).fetchall()
    if not rows:
        print('还没有码')
        return
    print(f'{"码":<17} {"余量":>6} {"总量":>6}  备注 / 首次使用 / 最后使用')
    for code, total, used, note, fu, lu in rows:
        left = max(0, total - used)
        flag = '  ' if left else '已用完'
        print(f'{code:<17} {left:>6} {total:>6}  {flag} {note or ""}  {fu or ""} {lu or ""}')
    print(f'共 {len(rows)} 个，剩余合计 '
          f'{sum(max(0, t - u) for _, t, u, *_ in rows)} 次')


def cmd_add(conn, code, quota):
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    row = conn.execute('SELECT total,used FROM codes WHERE code=?', (code,)).fetchone()
    if row:
        conn.execute('UPDATE codes SET total=total+? WHERE code=?', (quota, code))
        print(f'{code} 加 {quota} 次，现在总量 {row[0] + quota}')
    else:
        conn.execute('INSERT INTO codes(code,total,used,created_at,note) VALUES(?,?,0,?,?)',
                     (code, quota, now, 'manual'))
        print(f'{code} 新建，{quota} 次')
    conn.commit()


def cmd_revoke(conn, code):
    row = conn.execute('SELECT total,used FROM codes WHERE code=?', (code,)).fetchone()
    if not row:
        print('没有这个码')
        return
    conn.execute('UPDATE codes SET used=total WHERE code=?', (code,))
    conn.commit()
    print(f'{code} 已作废')


def cmd_stats(conn):
    today = time.strftime('%Y-%m-%d')
    n_today = conn.execute(
        "SELECT COUNT(*) FROM usage_log WHERE at LIKE ? AND ok=1", (today + '%',)
    ).fetchone()[0]
    total_ok = conn.execute(
        'SELECT COUNT(*) FROM usage_log WHERE ok=1').fetchone()[0]
    codes = conn.execute('SELECT COUNT(*) FROM codes').fetchone()[0]
    used = conn.execute('SELECT COALESCE(SUM(used),0) FROM codes').fetchone()[0]
    left = conn.execute(
        'SELECT COALESCE(SUM(total-used),0) FROM codes').fetchone()[0]
    print(f'今天成功转发 {n_today} 次')
    print(f'累计成功转发 {total_ok} 次')
    print(f'码 {codes} 个，已用 {used} 次，剩余 {left} 次')


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    conn = connect()

    if cmd == 'gen':
        count = int(sys.argv[2]) if len(sys.argv) > 2 else 10
        quota = int(sys.argv[3]) if len(sys.argv) > 3 else 300
        note = ''
        if '--note' in sys.argv:
            note = sys.argv[sys.argv.index('--note') + 1]
        cmd_gen(conn, count, quota, note)
    elif cmd == 'list':
        cmd_list(conn, only_unused='--unused' in sys.argv)
    elif cmd == 'add':
        cmd_add(conn, sys.argv[2], int(sys.argv[3]))
    elif cmd == 'revoke':
        cmd_revoke(conn, sys.argv[2])
    elif cmd == 'stats':
        cmd_stats(conn)
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
