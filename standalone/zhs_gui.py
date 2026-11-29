#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树答题 · 图形界面
================================================================================
和 zhs_standalone.py 共用同一套核心逻辑（读屏 / 题库 / AI / 点击），
这里只负责窗口、按钮、日志和线程。

启动：
    python  zhs_gui.py                        # 用同目录的 config.json
    pythonw zhs_gui.py                        # 不弹控制台窗口
    python  zhs_gui.py --config 别的.json

按钮：
    扫描    只读页面，把看到的东西念出来（不点任何东西）
    干跑    识别 + 算答案，打印"将点哪里"，但不动鼠标
    开始    真的移动鼠标点选项（先检查页面，再二次确认）
    停止    尽快收手（也可以按 Esc，或把鼠标甩到屏幕左上角）
================================================================================
"""

import argparse
import json
import os
import queue
import sys
import threading
import tkinter as tk
import traceback
from tkinter import messagebox, ttk

import zhs_standalone as core


HERE = os.path.dirname(os.path.abspath(__file__))

# ── 配色 ────────────────────────────────────────────────────────────
BG = '#15161a'          # 窗口底色
BG_CARD = '#1b1d22'     # 卡片/日志外框
LOG_BG = '#101114'      # 日志区
BORDER = '#2b2e35'
FG = '#e8eaee'
FG_MUTED = '#868c96'
FG_DIM = '#5d626b'

ACCENT = '#4c8dff'      # 主色（蓝）
OK = '#35c26a'          # 成功/运行中
WARN = '#f0b93b'
DANGER = '#f2545b'

LOG_COLORS = {
    'ok':    '#4ec97a',
    'warn':  '#f0b93b',
    'err':   '#f26d6d',
    'round': '#5b9dff',
    'arrow': '#9fc4ff',
    'dim':   '#7c828d',
    'norm':  '#cfd3da',
}

BTN_KINDS = {
    # kind: (底色, 悬停, 文字, 禁用底, 禁用字)
    'normal':  ('#2a2d34', '#353941', '#e8eaee', '#22252a', '#5d626b'),
    'primary': ('#3b76e8', '#4a85f5', '#ffffff', '#2a3550', '#5d626b'),
    'danger':  ('#3a2126', '#4d2a31', '#f2797f', '#232529', '#5d626b'),
    'ghost':   ('#1f2126', '#2a2d34', '#aeb4bf', '#1c1e22', '#4d525a'),
}


# ══════════════════════════════════════════════════════════════════
#  自绘控件（tk 没有圆角，用 Canvas 画）
# ══════════════════════════════════════════════════════════════════
class RoundButton(tk.Canvas):
    def __init__(self, master, text, command, *, kind='normal', width=92,
                 height=34, radius=9, font=None, bg=BG):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, takefocus=0)
        self._text = text
        self._cmd = command
        self._kind = kind
        # 注意：不能用 self._w / self._h —— tkinter 自己用 _w 存控件路径，覆盖了就全崩
        self._cw, self._ch, self._r = width, height, radius
        self._font = font
        self._state = 'normal'
        self._hover = False
        self.configure(cursor='hand2')
        self.bind('<Enter>', self._enter)
        self.bind('<Leave>', self._leave)
        self.bind('<ButtonRelease-1>', self._release)
        self._redraw()

    def _colors(self):
        b, hov, fg, dis, disfg = BTN_KINDS[self._kind]
        if self._state == 'disabled':
            return dis, disfg
        return (hov if self._hover else b), fg

    def _round_rect(self, fill):
        r, w, h = self._r, self._cw, self._ch
        pts = [r, 1, w - r, 1, w - 1, 1, w - 1, r, w - 1, h - r, w - 1, h - 1,
               w - r, h - 1, r, h - 1, 1, h - 1, 1, h - r, 1, r, r, 1]
        self.create_polygon(pts, smooth=True, fill=fill, outline=fill)

    def _redraw(self):
        self.delete('all')
        fill, fg = self._colors()
        self._round_rect(fill)
        self.create_text(self._cw / 2, self._ch / 2 + 1, text=self._text,
                         fill=fg, font=self._font)

    def _enter(self, _e):
        self._hover = True
        self._redraw()

    def _leave(self, _e):
        self._hover = False
        self._redraw()

    def _release(self, _e):
        if self._state == 'normal' and self._hover and self._cmd:
            self._cmd()

    def set_state(self, state):
        self._state = state
        if state == 'disabled':
            self._hover = False
            self.configure(cursor='')
        else:
            self.configure(cursor='hand2')
        self._redraw()


class Toggle(tk.Canvas):
    """自绘的「置顶」小开关。"""

    def __init__(self, master, text, var, command, *, font=None, bg=BG):
        super().__init__(master, width=104, height=26, bg=bg,
                         highlightthickness=0, bd=0, takefocus=0)
        # 同 RoundButton：_w/_h 是 tkinter 内部字段，别碰
        self._cw, self._ch = 104, 26
        self._text = text
        self._var = var
        self._cmd = command
        self._font = font
        self.configure(cursor='hand2')
        self.bind('<Button-1>', self._click)
        self._redraw()

    def _click(self, _e):
        self._var.set(not self._var.get())
        self._redraw()
        if self._cmd:
            self._cmd()

    def _redraw(self):
        self.delete('all')
        on = bool(self._var.get())
        self.create_text(0, self._ch / 2, text=self._text, anchor='w',
                         fill=FG_MUTED, font=self._font)
        x0 = self._cw - 48
        track = ACCENT if on else '#2a2d34'
        # 胶囊轨道
        self.create_polygon([x0 + 11, 5, x0 + 33, 5, x0 + 44, 5, x0 + 44, 13,
                             x0 + 44, 21, x0 + 33, 21, x0 + 11, 21, x0, 21,
                             x0, 13, x0, 5, x0 + 11, 5],
                            smooth=True, fill=track, outline=track)
        cx = x0 + 33 if on else x0 + 11
        self.create_oval(cx - 8, 5, cx + 8, 21, fill='#ffffff', outline='')


class StatusDot(tk.Canvas):
    def __init__(self, master, bg=BG):
        super().__init__(master, width=16, height=16, bg=bg,
                         highlightthickness=0, bd=0)
        self._color = FG_DIM
        self._redraw()

    def set(self, color):
        self._color = color
        self._redraw()

    def _redraw(self):
        self.delete('all')
        self.create_oval(3, 3, 13, 13, fill=self._color, outline='')


# ══════════════════════════════════════════════════════════════════
class App:
    def __init__(self, root, cfg_path):
        self.root = root
        self.cfg_path = cfg_path
        self.cfg = core.load_config(cfg_path)
        self.stop_event = threading.Event()
        self.worker = None
        self.logq = queue.Queue()

        self.dpi = self._setup_dpi()
        self.s = max(1.0, self.dpi / 96.0)

        root.title('智慧树答题助手')
        root.configure(bg=BG)
        root.minsize(int(560 * self.s), int(390 * self.s))
        self._place_window()
        self._build()

        root.bind('<Escape>', lambda e: self.on_stop())
        root.protocol('WM_DELETE_WINDOW', self.on_close)

        self._drain()
        self.push_log('就绪。先点「扫描」确认能读到题，再「干跑」，最后才「开始」。')

    # ── 外观 ────────────────────────────────────────────────────
    def _setup_dpi(self):
        """
        pyautogui 导入时已经把进程设成 DPI 感知，Windows 就不会再帮我们缩放，
        所以字体和窗口尺寸都得自己按 DPI 放大，否则在 2K/200% 屏上小得看不清。
        """
        try:
            dpi = float(self.root.winfo_fpixels('1i'))
        except Exception:
            dpi = 96.0
        if dpi < 96:
            dpi = 96.0
        try:
            self.root.tk.call('tk', 'scaling', dpi / 72.0)
        except Exception:
            pass
        return dpi

    def _place_window(self):
        sw = self.root.winfo_screenwidth()
        w, h = int(640 * self.s), int(470 * self.s)
        x = max(0, sw - w - int(36 * self.s))
        self.root.geometry(f'{w}x{h}+{x}+{int(48 * self.s)}')

    def _build(self):
        s, pad = self.s, int(6 * self.s)
        f_title = ('Microsoft YaHei UI', 12, 'bold')
        f_ui = ('Microsoft YaHei UI', 10)
        f_small = ('Microsoft YaHei UI', 9)

        # 顶栏：状态灯 + 标题 + 置顶开关
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill='x', padx=int(14 * s), pady=(int(12 * s), 0))

        self.dot = StatusDot(top, bg=BG)
        self.dot.pack(side='left', pady=(int(2 * s), 0))

        tk.Label(top, text='智慧树答题助手', bg=BG, fg=FG,
                 font=f_title).pack(side='left', padx=(int(6 * s), 0))

        self.keep_top = tk.BooleanVar(value=True)
        Toggle(top, '置顶', self.keep_top, self._apply_topmost,
               font=f_small, bg=BG).pack(side='right')
        self._apply_topmost()

        # 状态文字
        self.status = tk.Label(self.root, text='就绪', bg=BG, fg=FG_MUTED,
                               font=f_small, anchor='w')
        self.status.pack(fill='x', padx=int(14 * s), pady=(int(2 * s), 0))

        # 按钮行
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill='x', padx=int(14 * s), pady=(int(10 * s), int(10 * s)))

        self.btn_scan = RoundButton(bar, '扫描', self.on_scan, kind='normal',
                                    width=int(84 * s), height=int(34 * s), font=f_ui)
        self.btn_dry = RoundButton(bar, '干跑', self.on_dry, kind='normal',
                                   width=int(84 * s), height=int(34 * s), font=f_ui)
        self.btn_run = RoundButton(bar, '开始', self.on_run, kind='primary',
                                   width=int(84 * s), height=int(34 * s), font=f_ui)
        self.btn_stop = RoundButton(bar, '停止', self.on_stop, kind='danger',
                                    width=int(84 * s), height=int(34 * s), font=f_ui)
        self.btn_clear = RoundButton(bar, '清空', self.clear_log, kind='ghost',
                                     width=int(72 * s), height=int(34 * s), font=f_ui)
        for b in (self.btn_scan, self.btn_dry, self.btn_run, self.btn_stop):
            b.pack(side='left', padx=(0, int(8 * s)))
        self.btn_stop.set_state('disabled')
        self.btn_clear.pack(side='right')

        # 底栏先 pack 到底部，否则会被下面 expand 的日志窗挤成 1x1
        self.foot = tk.Label(self.root, text=self._foot_text(), anchor='w',
                             bg=BG, fg=FG_DIM, font=f_small)
        self.foot.pack(side='bottom', fill='x', padx=int(14 * s),
                       pady=(0, int(10 * s)))

        # 日志（外面套一圈 1px 边框，tk 没有 border-radius，靠颜色差模拟卡片）
        wrap = tk.Frame(self.root, bg=BORDER)
        wrap.pack(fill='both', expand=True, padx=int(14 * s), pady=(0, pad))

        self.log = tk.Text(wrap, wrap='char', relief='flat', bd=0, height=8,
                           bg=LOG_BG, fg=LOG_COLORS['norm'], insertbackground=LOG_BG,
                           selectbackground='#2f3a4d', padx=int(10 * s), pady=int(8 * s),
                           font=('Consolas', 9), spacing1=1, spacing3=2,
                           highlightthickness=0)
        # 原生 tk.Scrollbar 在 Windows 上永远是系统灰，用 clam 主题的 ttk 才能上色
        style = ttk.Style()
        try:
            style.theme_use('clam')
        except Exception:
            pass
        style.configure('Dark.Vertical.TScrollbar',
                        background='#32363e', troughcolor=LOG_BG,
                        bordercolor=LOG_BG, darkcolor='#32363e', lightcolor='#32363e',
                        arrowcolor='#7d838c', relief='flat', arrowsize=int(10 * s))
        style.map('Dark.Vertical.TScrollbar',
                  background=[('active', '#414651')])
        sb = ttk.Scrollbar(wrap, orient='vertical', style='Dark.Vertical.TScrollbar',
                           command=self.log.yview)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y', padx=(0, 1), pady=1)
        self.log.pack(side='left', fill='both', expand=True, padx=(1, 0), pady=1)
        self.log.configure(state='disabled')

        for tag, color in LOG_COLORS.items():
            self.log.tag_configure(tag, foreground=color)

    def _apply_topmost(self):
        try:
            self.root.attributes('-topmost', bool(self.keep_top.get()))
        except Exception:
            pass

    def _foot_text(self):
        ai = 'AI 开' if self.cfg.get('ai', {}).get('enabled') else 'AI 关'
        verify = '点前复核 开' if self.cfg.get('verify_before_click', True) else '点前复核 关'
        return f'{ai} · 题库 {self._bank_count()} 条 · {verify} · 停止：Esc / 鼠标甩到屏幕左上角'

    def _bank_count(self):
        p = self.cfg.get('bank_path') or 'bank.json'
        if not os.path.isabs(p):
            p = os.path.join(HERE, p)
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
            return len(data) if isinstance(data, list) else 0
        except Exception:
            return 0

    # ── 日志 ────────────────────────────────────────────────────
    @staticmethod
    def _tag_for(line):
        s = line.lstrip()
        if s.startswith(('✅', '✔')):
            return 'ok'
        if s.startswith('⚠'):
            return 'warn'
        if s.startswith(('✗', '❌')):
            return 'err'
        if s.startswith('───'):
            return 'round'
        if s.startswith('──'):
            return 'dim'
        if s.startswith(('→', '↻', '将点')) or '→' in s[:10]:
            return 'arrow'
        if s.startswith('⏹'):
            return 'warn'
        return 'norm'

    def push_log(self, line):
        """任何线程都能调，真正写控件在 _drain 里做。"""
        line = str(line)
        # 从控制台启动时顺手 echo 一份，方便排查（pythonw 下 stdout 是 None）
        if sys.stdout is not None:
            try:
                print(line, flush=True)
            except Exception:
                pass
        self.logq.put(line)

    def _drain(self):
        got = []
        while True:
            try:
                got.append(self.logq.get_nowait())
            except queue.Empty:
                break
        if got:
            self.log.configure(state='normal')
            for line in got:
                self.log.insert('end', line + '\n', self._tag_for(line))
            # 超过 3000 行就砍掉前面，免得跑久了越拖越慢
            try:
                if int(self.log.index('end-1c').split('.')[0]) > 3000:
                    self.log.delete('1.0', '500.0')
            except Exception:
                pass
            self.log.see('end')
            self.log.configure(state='disabled')
        self.root.after(80, self._drain)

    def clear_log(self):
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        self.log.configure(state='disabled')

    # ── 任务调度 ────────────────────────────────────────────────
    def _busy(self):
        return bool(self.worker and self.worker.is_alive())

    def _set_busy(self, busy, status=None, dot=None):
        for b in (self.btn_scan, self.btn_dry, self.btn_run):
            b.set_state('disabled' if busy else 'normal')
        self.btn_stop.set_state('normal' if busy else 'disabled')
        if status:
            self.status.configure(text=status)
        if dot:
            self.dot.set(dot)
        elif not busy:
            self.dot.set(FG_DIM)

    def _start(self, job, status, dot=ACCENT):
        if self._busy():
            return
        self.stop_event.clear()
        try:
            self.cfg = core.load_config(self.cfg_path)   # 每次重新读，改配置不用重启
            self.foot.configure(text=self._foot_text())
        except Exception as e:
            self.push_log(f'✗ 配置读不了: {type(e).__name__}: {e}')
            self.dot.set(DANGER)
            return
        self._set_busy(True, status, dot)

        def runner():
            # UIA 底下是 COM：工作线程必须自己 CoInitialize，
            # 否则第一次读屏就抛 "尚未调用 CoInitialize"（主线程不受影响）。
            com_inited = False
            try:
                import comtypes
                comtypes.CoInitialize()
                com_inited = True
            except Exception:
                pass
            failed = False
            try:
                job()
            except Exception as e:
                failed = True
                name = type(e).__name__
                if 'PyAutoGUI' in name or 'FailSafe' in str(e):
                    self.push_log('⏹ 触发了 pyautogui 的 FAILSAFE（鼠标在屏幕左上角），已停止')
                else:
                    self.push_log(f'✗ 出错: {name}: {e}')
                    for ln in traceback.format_exc().splitlines()[-6:]:
                        self.push_log('  ' + ln[:118])
            finally:
                if com_inited:
                    try:
                        import comtypes
                        comtypes.CoUninitialize()
                    except Exception:
                        pass
                self.root.after(0, lambda: self._set_busy(
                    False, '出错' if failed else '就绪',
                    DANGER if failed else OK))

        self.worker = threading.Thread(target=runner, daemon=True)
        self.worker.start()

    # ── 按钮 ────────────────────────────────────────────────────
    def on_scan(self):
        def job():
            self.push_log('── 扫描当前页面 ──')
            n = core.probe_mode(self.cfg, log=self.push_log)
            self.push_log(f'── 扫描结束：{n} 道题 ──')
            if n == 0:
                self.push_log('没识别到题。确认题目页是【当前激活的标签页】，不是后台标签。')
        self._start(job, '扫描中…')

    def on_dry(self):
        def job():
            cfg = dict(self.cfg)
            cfg['dry_run'] = True
            self.push_log('── 干跑：只识别+算答案，不动鼠标（只看当前一屏）──')
            core.run_loop(cfg, once=True, should_stop=self.stop_event.is_set,
                          log=self.push_log)
        self._start(job, '干跑中…')

    def on_run(self):
        if self._busy():
            return

        # 先做一次"这页像不像作业页"的检查，再弹确认框。
        # 顺序反了的话体验很差：点了确定才被告知页面不对。
        try:
            cfg = core.load_config(self.cfg_path)
            rd = core.ScreenReader(cfg['browser_keyword'])
            if not rd.connect():
                messagebox.showwarning('没找到浏览器',
                                       '没有可用的浏览器窗口。\n先打开 Edge/Chrome 的题目页。')
                return
            title = (rd.win.Name or '').replace('\u200b', '')[:70]
            items = rd.read()
            if not core.looks_like_exam(items):
                messagebox.showwarning(
                    '这页不像作业/考试页',
                    f'当前窗口：{title}\n\n'
                    '页面里没有"提交作业 / 下一题 / 总题数"这类特征，'
                    '多半不是题目页（或者题目页在后台标签）。\n\n'
                    '先切到题目页，点「扫描」确认能读到题，再回来点「开始」。')
                return
            n = len(core.group_questions(items))
        except Exception as e:
            messagebox.showerror('检查失败', f'{type(e).__name__}: {e}')
            return

        if not messagebox.askokcancel(
                '确认开始',
                f'窗口：{title}\n当前识别到 {n} 道题\n\n'
                '接下来会真的移动鼠标、点击选项。\n\n'
                '开始前请确认：\n'
                '· 浏览器窗口是可见的，没有被别的窗口盖住\n'
                '· 跑起来之后别去点别的窗口（会抢焦点、点错地方）\n\n'
                '紧急停止：把鼠标甩到屏幕左上角，或按 Esc。\n\n继续？'):
            return

        def job():
            cfg2 = dict(self.cfg)
            cfg2['dry_run'] = False
            self.push_log('── 实点开始 ──')
            core.run_loop(cfg2, should_stop=self.stop_event.is_set, log=self.push_log)
        self._start(job, '运行中…', OK)

    def on_stop(self):
        if self._busy():
            self.stop_event.set()
            self.push_log('⏹ 收到停止请求，正在收手…')
            self.status.configure(text='停止中…')
            self.dot.set(WARN)

    def on_close(self):
        if self._busy():
            if not messagebox.askokcancel('还在跑', '任务还没结束，直接关掉窗口？'):
                return
            self.stop_event.set()
        self.root.after(120, self.root.destroy)


def main():
    ap = argparse.ArgumentParser(description='智慧树答题助手（图形界面）')
    ap.add_argument('--config', default=os.path.join(HERE, 'config.json'), help='配置文件')
    args = ap.parse_args()

    root = tk.Tk()
    App(root, args.config)
    root.mainloop()


if __name__ == '__main__':
    main()
