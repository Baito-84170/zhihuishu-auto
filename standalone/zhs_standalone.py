#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智慧树独立答题程序（无注入版）
================================================================================
设计目标：不装扩展、不注入任何脚本、不修改页面 —— 智慧树的"异常脚本"检测抓不到。

原理：
    1. Windows UIA（UI Automation）→ 从浏览器【外部】读取页面文本 + 精确屏幕坐标
    2. 按坐标把扁平文本重建成"题干 + 选项"结构
    3. 题库 / AI 算出答案
    4. pyautogui（底层 SendInput）→ 发真实鼠标点击，等价人手操作

用法：
    python zhs_standalone.py --config config.json          # 正常运行
    python zhs_standalone.py --dry-run                     # 只识别不点击
    python zhs_standalone.py --probe                       # 诊断：看能读到什么
    python zhs_standalone.py --once                        # 只处理当前一屏

依赖：
    pip install uiautomation pyautogui
================================================================================
"""

import argparse
from collections import deque
import ctypes
import difflib
import json
import os
import random
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error

# pythonw / 双击 exe 启动时没有控制台，sys.stdout 可能是 None ——
# 无脑 reconfigure 会让 import 直接崩掉，GUI 那边就完全起不来。
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None:
        try:
            _stream.reconfigure(encoding='utf-8')
        except Exception:
            pass

try:
    import uiautomation as auto
except ImportError:
    print('缺少依赖: pip install uiautomation pyautogui')
    sys.exit(1)

try:
    import pyautogui
    # 不用 pyautogui 自带的 FAILSAFE。
    # 它的判定只有一条：光标正好落在 (0,0) 就抛 FailSafeException。
    # 在换过分辨率 / 多屏 / 高 DPI 的机器上，我们自己 SetCursorPos 到某个
    # 越界坐标时会被系统夹到 (0,0)，于是下一句 pyautogui 调用直接炸 ——
    # 用户根本没碰鼠标，却"触发紧急停止"。第二台机器上必现。
    # 现在改成自己判：光标在左上角**连续停留**才算，见 corner_guard()。
    pyautogui.FAILSAFE = False
    pyautogui.PAUSE = 0.05
except ImportError:
    print('缺少依赖: pip install pyautogui')
    sys.exit(1)


# ══════════════════════════════════════════════════════════════════
#  配置
# ══════════════════════════════════════════════════════════════════
DEFAULT_CONFIG = {
    "dry_run": True,
    # "exam"    = 一场考试/作业，答完一屏翻下一屏（老模式，有「下一题」按钮）
    # "scroll"  = 长页面滚动式：所有题目排在同一页，没有「下一题」，
    #             一题一题往下滚着做，最后点提交（如 istp-learning-center）
    # "mastery" = 知识点掌握度：116 个方框逐个进去答题 → 提交 → 退回列表 → 下一个
    "mode": "exam",
    "interval_ms": 800,
    "browser_keyword": "edge",
    "bank_path": "bank.json",
    # 点之前重读一次页面，按"题干 + 字母"重新定位目标选项。
    # AI 要想几秒，这期间页面可能重排/滚动/弹窗，缓存的坐标会过期。
    "verify_before_click": True,
    # 答完最后一题后自动点「提交」。默认关 —— 提交不可逆，
    # 要开就在 config.json 里写 "auto_submit": true。
    "auto_submit": False,
    # 任务**真正全部做完**之后自动关机（挂机跑一整晚用得上）。
    # 只在"做完了"时触发：被终止、出错、额度用完、碰到验证码、到次数上限
    # 一律不关。下达关机命令后还有 60 秒可以 `shutdown /a` 反悔。
    "auto_shutdown": False,
    "auto_shutdown_delay": 60,
    "ai": {
        "enabled": False,
        # "" = 还没选；"self" = 用用户自己的 key；"author" = 走作者的中转服务
        "mode": "",
        "base_url": "https://api.deepseek.com/chat/completions",
        "api_key": "",
        "model": "deepseek-chat",
        # author 模式用：作者部署的中转地址（**作者的 key 只放在服务端**，
        # 绝不打进客户端 —— 进了包就等于公开，任何"加密"都只是拖时间）
        "relay_url": "",
        # author 模式用：额度码（ZHS-XXXX-XXXX）。不是 API key ——
        # 作者的 key 只在服务端，这个码只决定"能问几次"。
        "relay_code": "",
        "timeout": 25,
        # 让模型先分析再给答案：准确率明显更高，token 多花一百来个
        "reasoning": True,
        # 自洽采样：同一题问 N 次取多数票。1=关闭；3=准确率再升一档，成本×3
        "samples": 1,
        "sample_temperature": 0.7,
    },
    "click_offset_x": 0,
    "smooth_move": True,
    "chapters": {
        "max_chapters": 100,
        "max_pages": 300,
        "page_timeout": 12,
        "chapter_open_timeout": 30,
        "chapter_open_delay": 1.2,
        "poll_interval": 0.08,
        "interval_ms": 0,
        "fast_click": True,
        "list_scroll_limit": 60,
    },
    # ── 知识点掌握度模式专用 ──
    # 一个知识点就是一次独立的小测（实测 5 题），进去答完必须提交、
    # 退出、再点下一个方框。这些参数只在这个模式下生效。
    "mastery": {
        # 每个知识点小测答完是否自动点「提交」。默认开 —— 这个模式下
        # 不提交就等于白跑一趟（掌握度不会涨），所以要开。
        "auto_submit": True,
        # 本次最多跑几个知识点。0 = 不限制（116 个方框全跑一遍）
        "limit_per_run": 0,
        # 已经跑过的知识点跳过（记在 state_file 里，重启继续）
        "skip_done": True,
        # 方框颜色 = 掌握度分档（绿=全对/橙=一般/粉=薄弱/灰=没做过）。
        # 绿色直接跳过；其余的重做。
        "skip_green": True,
        # 重做到全绿为止：每遍只挑非绿的做，做完重扫，还有非绿的就再来一遍
        "redo_till_green": True,
        # "全对"的分数线。颜色只分到档（绿=80~100），
        # 真正算数的只有悬浮框里的百分比，所以这条决定什么算完成。
        "target_pct": 100,
        # 单个方框最多**当场**重做几次（交完卷读到不满分就立刻再来一次）。
        # 这是"一趟跑完"的关键：不靠反复重跑，而是一个点内补到满分。
        "max_attempts": 3,
        # 整页最多做几遍。配合 redo_till_green：一遍做完核对绿色，
        # 还有不满分的就再来一遍。**0 或负数 = 一直做到全绿**（内部安全上限 10 遍）。
        # 以前这里是 1 —— 那些"一遍补不满分"的方框就永远留着了，
        # 用户看到的是"到 max_passes 上限，没做完"。
        "max_passes": 3,
        # 排序：order=按页面上看到的顺序（一行行往下）；worst=先补最差的
        "priority": "order",
        "state_file": "mastery_state.json",
        # 点开方框后等小测页加载的时间（秒）。机器慢就调大
        "wait_open": 2.2,
        # 提交后退回列表页等的时间
        "wait_back": 2.5,
        # 翻到下一题后等的时间
        "wait_page": 1.6,
        # 单个知识点最多翻多少屏，防死循环
        "max_pages": 40,
        # 遇到验证码就停手，交给人点
        "stop_on_captcha": True,
        # 交卷后把结果页上的「正确答案」抄进题库（bank.json）。
        # 下一次遇到同一题直接命中，既省钱又不会重蹈上次的错。
        "grab_answers": True,
        # 是否把提交后的整页文字存进 result_page.txt（排查用）
        "dump_result": True,
        "dump_limit": 5,
    },
}


def app_dir():
    """
    "用户数据"该放在哪：打包成 exe 之后是 exe 所在目录（config.json / bank.json
    要挨着 exe，用户才好改），没打包时是脚本目录。
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir():
    """只读资源（webui.html 之类被打进包里的东西）在哪。"""
    base = getattr(sys, '_MEIPASS', None)
    if base:
        return base
    return os.path.dirname(os.path.abspath(__file__))


def user_data_dir():
    """%LOCALAPPDATA%\\ZHS-Assistant，取不到就返回空串。"""
    try:
        base = os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA')
        if base:
            return os.path.join(base, 'ZHS-Assistant')
    except Exception:
        pass
    return ''


def default_config_path():
    """
    出厂默认配置在哪。

    发布包里叫 config.default.json；源码目录里叫 config.template.json。
    两个都认 —— 否则开发时跑一下会自动生成一份空配置，
    把已有的设置盖住。
    """
    for base in (app_dir(), resource_dir()):
        if not base:
            continue
        for fname in ('config.default.json', 'config.template.json'):
            p = os.path.join(base, fname)
            if os.path.exists(p):
                return p
    return ''


def user_config_path(name='config.json'):
    """
    用户配置该放哪 —— 它的位置决定了升级会不会丢 key。

    优先级：
      1. 程序目录里**已有** config.json（老用户，原地继续用，别搬家）
      2. 用户数据目录（%LOCALAPPDATA%\\ZHS-Assistant\\config.json）
      3. 程序目录（本地数据目录不可写时的兜底）

    为什么不直接放程序目录：每次升级解压覆盖，config.json 会被出厂配置
    顶掉，用户就得重新填一遍 API key。搬到用户数据目录就彻底不受影响。
    """
    if os.path.isabs(name):
        return name
    legacy = os.path.join(app_dir(), name)
    if os.path.exists(legacy):
        return legacy
    base = user_data_dir()
    if base:
        try:
            os.makedirs(base, exist_ok=True)
            return os.path.join(base, name)
        except Exception:
            pass
    return legacy


def ensure_user_config(name='config.json', log=None):
    """
    保证用户配置文件存在：没有就从出厂默认复制一份（并清空凭据）。

    这样安装包可以只带 config.default.json、不带 config.json ——
    升级解压时永远不会覆盖用户自己的配置。
    """
    target = user_config_path(name)
    if os.path.exists(target):
        return target
    src = default_config_path()
    if not src:
        return target            # 没有出厂模板：调用方会退回内置 DEFAULT_CONFIG
    try:
        os.makedirs(os.path.dirname(target) or '.', exist_ok=True)
        with open(src, 'r', encoding='utf-8') as f:
            body = f.read()
        try:
            data = json.loads(body)
            ai = data.get('ai') or {}
            ai['api_key'] = ''
            ai['relay_code'] = ''
            ai['mode'] = ''
            data['ai'] = ai
            body = json.dumps(data, ensure_ascii=False, indent=2)
        except Exception:
            pass
        with open(target, 'w', encoding='utf-8') as f:
            f.write(body)
        if log:
            log(f'已在 {target} 创建配置文件')
    except Exception:
        pass
    return target


def resolve_side_file(name, default='config.json'):
    """
    在几个地方找同名文件：程序目录 → 用户数据目录 → 资源包 → 当前工作目录。
    找不到就返回**用户**该用的路径（调用方会退回默认配置）。

    config.json 走专门分支：老位置已有就用它，否则用户数据目录 ——
    保证升级覆盖解压不会丢配置。
    """
    if not name:
        name = default
    if os.path.isabs(name):
        return name
    if name == 'config.json':
        return user_config_path(name)
    # 题库同理：升级覆盖解压不能把攒了几百条的 bank.json 顶掉
    if name == 'bank.json':
        legacy_bank = os.path.join(app_dir(), name)
        if os.path.exists(legacy_bank):
            return legacy_bank
        base = user_data_dir()
        if base:
            try:
                os.makedirs(base, exist_ok=True)
                return os.path.join(base, name)
            except Exception:
                pass
        return legacy_bank
    for base in (app_dir(), user_data_dir(), resource_dir(), os.getcwd()):
        if not base:
            continue
        p = os.path.join(base, name)
        if os.path.exists(p):
            return p
    return os.path.join(app_dir(), name)


def load_config(path):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    # 先解析路径，再看文件在不在 —— 顺序反了就不会触发自动创建
    # （Console 传进来的是绝对路径，早先那版判断 `path in ('config.json',)`
    # 永远不成立，结果配置文件根本没被创建出来）。
    path = resolve_side_file(path, 'config.json')
    if not (path and os.path.exists(path)):
        # 配置文件不存在就按出厂默认造一份 —— 安装包里根本不用带
        # config.json，用户升级覆盖解压也不会把已有配置顶掉。
        try:
            ensure_user_config('config.json')
        except Exception:
            pass
        path = resolve_side_file('config.json', 'config.json')
    if path and os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f:
            user = json.load(f)
        if not isinstance(user, dict):
            raise ValueError('config.json 的顶层必须是对象')
        for k, v in user.items():
            if k in ('ai', 'mastery', 'chapters'):
                if not isinstance(v, dict):
                    raise ValueError(f'config.json 的 {k} 必须是对象')
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


def save_config(path, data):
    """同目录写临时文件后替换，写入失败时保留原配置。"""
    path = os.path.abspath(path)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                         dir=os.path.dirname(path),
                                         prefix='.config-', suffix='.tmp',
                                         delete=False) as f:
            temp_path = f.name
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def needs_ai_setup(cfg):
    """AI 还没配好？首次启动向导据此决定要不要弹出来。"""
    ai = cfg.get('ai') or {}
    mode = ai.get('mode') or ''
    if mode == 'self':
        return not (ai.get('api_key') and ai.get('base_url'))
    if mode == 'author':
        # 作者的 key 在服务端，客户端只需要一个额度码
        return not (ai.get('relay_url') and ai.get('relay_code'))
    return True


def ai_endpoint(cfg):
    """
    返回 (url, credential, model)。

    author 模式下 credential 是**额度码**，不是 API key ——
    作者的 DeepSeek key 只在服务端，客户端拿不到，逆向也拿不到。
    额度码会以 `Authorization: Bearer <码>` 发出去，服务端据此扣次数。
    """
    ai = cfg.get('ai') or {}
    model = ai.get('model') or 'deepseek-chat'
    if ai.get('mode') == 'author':
        return ((ai.get('relay_url') or '').strip(),
                (ai.get('relay_code') or '').strip(),
                model)
    return ((ai.get('base_url') or '').strip(),
            (ai.get('api_key') or '').strip(),
            model)


def quota_url(cfg):
    """
    额度查询地址：把 .../v1/chat/completions 换成 .../v1/quota。

    不能用 rsplit('/') 只砍最后一段 —— 那会得到 .../v1/chat/v1/quota。
    """
    url, _cred, _m = ai_endpoint(cfg)
    if not url:
        return ''
    u = url.strip().rstrip('/')
    for suffix in ('/chat/completions', '/completions'):
        if u.endswith(suffix):
            u = u[:-len(suffix)]
            break
    if u.endswith('/v1'):
        return u + '/quota'
    return u + '/v1/quota'


def fetch_quota(cfg, timeout=6):
    """
    查剩余额度。返回 dict（含 left/total/used）或 None。

    只读，不扣次数。界面用它在启动时和每轮之后刷新余量。
    """
    if (cfg.get('ai') or {}).get('mode') != 'author':
        return None
    url = quota_url(cfg)
    _u, cred, _m = ai_endpoint(cfg)
    if not url or not cred:
        return None
    req = urllib.request.Request(url, headers={'Authorization': f'Bearer {cred}'},
                                 method='GET')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
            return data if isinstance(data, dict) else None
    except Exception:
        return None


# 最近一次中转返回的剩余次数（响应头 X-Quota-Left）。
# 界面拿它实时显示，不用额外再发一次查询请求。
QUOTA_LIVE = {'left': None, 'total': None, 'master': False}


def quota_live():
    return dict(QUOTA_LIVE)


def preflight_quota(cfg, log=print):
    """
    开跑前看一眼额度，返回 False 表示不该开跑。

    只有作者模式有这一步：用自己 key 的人没有"额度"概念
    （余额不足是他自己的账单，我们不拦，也不该拦）。
    """
    if (cfg.get('ai') or {}).get('mode') != 'author':
        return True

    q = fetch_quota(cfg)
    if q is None:
        log('⚠ 查不到额度（中转没连上？）—— 继续，但中途可能报错')
        return True

    left = q.get('left')
    QUOTA_LIVE.update({'left': left, 'total': q.get('total'),
                       'master': bool(q.get('master'))})
    if q.get('master') or left == -1:
        log('💰 作者码：额度无限，不扣次数')
        return True
    if left == 0:
        log('⛔ 这个码的额度已经用完了（0 次）—— 先别跑')
        log('   买新码，或点底栏「重新配置 AI」换成自己的 key')
        return False

    samples = max(1, int((cfg.get('ai') or {}).get('samples', 1) or 1))
    per_point = 5 * samples          # 一个知识点大约 5 题 × 采样次数
    if left is not None and left < per_point:
        log(f'⚠ 额度只剩 {left} 次，不够做完一个知识点（约需 {per_point} 次）')
    elif left is not None and left < 100:
        log(f'⚠ 额度只剩 {left} 次，大概还能做 {left // per_point} 个知识点')
    else:
        log(f'💰 额度剩余 {left} / {q.get("total")} 次'
            f'（约 {left // per_point if left is not None else "?"} 个知识点）')
    return True


# ══════════════════════════════════════════════════════════════════
#  文本归一化（与浏览器版完全一致）
# ══════════════════════════════════════════════════════════════════
PUNCT = re.compile(r'[\s\u00a0，,。.、；;：:！!？?"\'“”‘’（）()【】\[\]〈〉《》<>·—\-_+=/*@#￥$%^&|\\~`]')
LEAD_NO = re.compile(r'^\s*(?:\d+[.、)]|第\s*\d+\s*题)\s*')
EMPTY_PAREN = re.compile(r'[（(]\s*[）)]')


def norm(s: str) -> str:
    s = LEAD_NO.sub('', str(s or ''))
    s = EMPTY_PAREN.sub('', s)
    s = PUNCT.sub('', s)
    return s.lower()


# ══════════════════════════════════════════════════════════════════
#  读屏
# ══════════════════════════════════════════════════════════════════
# 只认这些进程的窗口才可能是真浏览器。
BROWSER_PROCS = {
    'msedge.exe', 'chrome.exe', 'firefox.exe', 'brave.exe', 'opera.exe',
    'vivaldi.exe', 'chromium.exe', '360se.exe', '360chrome.exe',
    'sogouexplorer.exe', 'qqbrowser.exe', 'liebao.exe',
}

QUERY_LIMITED_INFORMATION = 0x1000


def proc_name(hwnd):
    """窗口所属进程的可执行文件名（小写）。拿不到就返回空串。"""
    try:
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ''
        h = ctypes.windll.kernel32.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid.value)
        if not h:
            return ''
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).lower()
            return ''
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return ''


def _safe_target(hwnd):
    """
    这个句柄能不能动？

    **这是"小窗乱飞"的根因防线。** UIA 给的 NativeWindowHandle 是缓存值，
    浏览器开开关关标签页之后它可能已经失效，而 Windows 会把同一个句柄号
    复用给新窗口 —— 于是我们以为在最大化浏览器，实际动的是自己的控制台
    小窗。两台笔记本都这样，说明跟机器无关，是句柄失效/复用。

    只允许操作真正的浏览器进程窗口：
      · 进程名必须在 BROWSER_PROCS 里
      · 读不到进程名（窗口已销毁）一律拒
    """
    try:
        hwnd = int(hwnd)
    except Exception:
        return False
    if hwnd <= 0:
        return False
    try:
        if not ctypes.windll.user32.IsWindow(hwnd):
            return False
    except Exception:
        return False
    if proc_name(hwnd) not in BROWSER_PROCS:
        return False
    return True


class ScreenReader:
    def __init__(self, browser_keyword='edge'):
        self.keyword = browser_keyword.lower()
        self.win = None
        self.doc = None
        self._named_ui = None
        self._named_conditions = {}
        self.preferred_title = ''

    def find_named_controls(self, names):
        """由 UIA 提供程序查名称，避免 Python 逐节点跨进程读取整棵树。"""
        if not self.win:
            return []
        try:
            if self._named_ui is None:
                import comtypes.client
                interfaces = comtypes.client.GetModule('UIAutomationCore.dll')
                self._named_ui = comtypes.client.CreateObject(
                    '{ff48dba4-60ef-4201-aa87-54103eef594e}', interface=interfaces.IUIAutomation)
            key = tuple(names)
            condition = self._named_conditions.get(key)
            if condition is None:
                for name in key:
                    term = self._named_ui.CreatePropertyCondition(30005, name)
                    condition = term if condition is None else self._named_ui.CreateOrCondition(condition, term)
                self._named_conditions[key] = condition
            elements = self.win.Element.FindAll(4, condition)  # TreeScope_Descendants
            items = []
            for index in range(min(elements.Length, 16)):
                element = elements.GetElement(index)
                if element.CurrentIsOffscreen or not element.CurrentIsEnabled:
                    continue
                rect = element.CurrentBoundingRectangle
                if rect.right <= rect.left or rect.bottom <= rect.top:
                    continue
                items.append({'text': element.CurrentName, 'cls': 'NamedControl', 'enabled': True,
                              'x': rect.left, 'y': rect.top, 'w': rect.right - rect.left,
                              'h': rect.bottom - rect.top, 'cx': (rect.left + rect.right) // 2,
                              'cy': (rect.top + rect.bottom) // 2})
            return items
        except Exception:
            # 无此接口的 UIA 提供程序仍使用原扫描路径。
            return []

    def _find_window(self):
        cands = []
        for w in auto.GetRootControl().GetChildren():
            try:
                if 'Chrome_WidgetWin' not in (w.ClassName or ''):
                    continue
                nm = (w.Name or '').replace('\u200b', '')
                if 'devtools' in nm.lower() or nm.startswith('智慧树答题'):
                    continue
                cands.append((w, nm, proc_name(int(w.NativeWindowHandle))))
            except Exception:
                pass

        # 1) 标题里带关键字，而且确实是浏览器进程
        for w, nm, proc in cands:
            if self.keyword in nm.lower() and proc in BROWSER_PROCS:
                return w
        # 2) 退一步：只要浏览器进程就行（标题可能还没加载完 / 是别的浏览器）
        for w, nm, proc in cands:
            if proc in BROWSER_PROCS:
                return w
        # 3) 不再瞎猜。
        # 以前这里是 cands[-1] —— Chromium 内核的豆包、VS Code、微信开发者工具
        # 都是 Chrome_WidgetWin_1，会被当成浏览器抓进来，把聊天记录当题目狂点。
        return None

    def _find_content_doc(self, max_depth=24):
        """
        枚举所有 Document，挑出真正的页面内容。

        注意：浏览器开着多个标签页时，UIA 树里可能有多个有内容的 Document。
        只按"文本最多"挑会选错（学习页往往比作业页文本多），
        所以先看有没有考试特征，再比文本量。
        """
        docs = []
        stack = deque([(self.win, 0)])
        while stack:
            node, d = stack.popleft()
            if d > max_depth:
                continue
            try:
                if node.ControlTypeName == 'DocumentControl':
                    docs.append(node)
                    continue
                kids = node.GetChildren()
            except Exception:
                continue
            for c in kids:
                stack.append((c, d + 1))

        best, best_score = None, -1
        for doc in docs:
            try:
                if doc.IsOffscreen:
                    continue
            except Exception:
                pass
            items = self._dump(doc, max_nodes=300)
            n = sum(1 for i in items if len(i['text']) >= 2)
            if n == 0:
                continue
            exam_hits = sum(1 for i in items if EXAM_HINT_RE.search(i['text']))
            # 知识点掌握度页（方框列表）没有"提交作业/下一题"这些字样，
            # 只按考试特征挑会挑到别的标签页上去。给它同等的权重。
            mastery_hits = sum(1 for i in items if MASTERY_HINT_RE.search(i['text']))
            assignment_hits = sum(1 for i in items if i['text'].strip() in ('未提交', '开始答题', '继续答题'))
            # 有考试/掌握度特征的权重远高于纯文本量
            score = (exam_hits + mastery_hits + assignment_hits) * 1000 + n
            if self.preferred_title:
                wanted = re.sub(r'[\s\u200b\ufeff]+', '', self.preferred_title)
                if any(wanted in re.sub(r'[\s\u200b\ufeff]+', '', it['text']) for it in items):
                    # 作业列表也有相同章节名；正在打开的题目文档应优先于旧列表。
                    score += 1000000 if assignment_hits else 2000000
            if score > best_score:
                best, best_score = doc, score
        return best

    def _dump(self, ctrl, max_nodes=8000, max_depth=80):
        out = []
        stack = deque([(ctrl, 0)])
        while stack and len(out) < max_nodes:
            node, depth = stack.popleft()
            if depth > max_depth:
                continue
            try:
                name = (node.Name or '').strip()
                if name:
                    r = node.BoundingRectangle
                    if r.width() > 0 and r.height() > 0:
                        try:
                            enabled = bool(node.IsEnabled)
                        except Exception:
                            enabled = True
                        out.append({
                            'text': name,
                            'cls': node.ControlTypeName,
                            'enabled': enabled,
                            'x': r.left,
                            'y': r.top,
                            'w': r.width(),
                            'h': r.height(),
                            'cx': r.left + r.width() // 2,
                            'cy': r.top + r.height() // 2,
                        })
                for c in node.GetChildren():
                    stack.append((c, depth + 1))
            except Exception:
                continue
        return out

    def connect_window(self):
        """只绑定浏览器，弹窗快捷识别不需要先扫描题目文档。"""
        self.win = self._find_window()
        self.doc = None
        return bool(self.win)

    def invalidate_document(self, preferred_title=''):
        """导航后丢弃仍有内容的旧 Document，下一次读取重新选择目标页。"""
        self.doc = None
        self.preferred_title = preferred_title

    def connect(self):
        self.win = self._find_window()
        if not self.win:
            return False
        self.doc = self._find_content_doc()
        return self.doc is not None

    def read(self):
        if not self.doc:
            if self.win:
                self.doc = self._find_content_doc()
            elif not self.connect():
                return []
            if self.doc is None:
                return []
        try:
            items = self._dump(self.doc)
            if not items:
                self.doc = None
                if self.connect():
                    return self._dump(self.doc)
            return items
        except Exception:
            self.doc = None
            return []

    def read_lists(self, max_depth=40):
        """
        按控件层级取「列表 → 列表项」，而不是靠扁平文本去猜。

        知识点掌握度页的结构是：章节标题 + 该章节的 list，
        list 下面每个 listitem 就是一个方框。
        扁平读法会把图例（掌握较好/掌握一般/遗漏点）和章节名
        一起混进方框名单里，点下去就是点空白。
        返回 [{'chapter': 章节名, 'items': [{'name','rect...'}...]}, ...]

        遍历必须是**深度优先前序**：章节标题和 list 是兄弟节点，
        只有按文档顺序走，轮到 list 时 hand[0] 才正好是它上面那个标题。
        最开始写成广度优先，兄弟之间不共享状态 —— 实测 114 个方框坐标全对，
        chapter 一个都没有，probe 里全是 '?'。
        """
        if not self.doc:
            if not self.connect():
                return []
        out = []
        try:
            root = self.doc
        except Exception:
            return []
        hand = ['']                      # 当前章节名，靠文档顺序在兄弟间传递
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > max_depth:
                continue
            try:
                cls = node.ControlTypeName
            except Exception:
                continue

            if cls == 'ListControl':
                try:
                    kids = node.GetChildren()
                except Exception:
                    kids = []
                items = []
                for li in kids:
                    try:
                        if li.ControlTypeName != 'ListItemControl':
                            continue
                        nm = (li.Name or '').strip()
                        r = li.BoundingRectangle
                        if not nm or r.width() <= 0 or r.height() <= 0:
                            continue
                        items.append({
                            'name': nm,
                            'chapter': hand[0],
                            'x': r.left, 'y': r.top,
                            'w': r.width(), 'h': r.height(),
                            'cx': r.left + r.width() // 2,
                            'cy': r.top + r.height() // 2,
                        })
                    except Exception:
                        continue
                if items:
                    out.append({'chapter': hand[0], 'items': items})
                # list 里面不会再有 list，别往下钻（省时间）
                continue

            try:
                if cls in ('TextControl', 'HeadingControl'):
                    nm = (node.Name or '').strip()
                    # 图例、统计数字不算章节名
                    if nm and not MASTERY_HINT_RE.search(nm) and 1 < len(nm) <= 40:
                        hand[0] = nm
            except Exception:
                pass

            try:
                kids = node.GetChildren()
            except Exception:
                continue
            # 逆序压栈 = 弹出时正好是文档顺序（深度优先前序）
            for c in reversed(kids):
                stack.append((c, depth + 1))
        return out

    def read_window(self, max_nodes=1500):
        """
        从**整个窗口**读，而不是只读当前 Document。

        Chromium 的悬浮层/弹层有时是独立的 HWND，或者挂在 Document 之外的
        容器里 —— 这时候 read() 看不到它，但东西其实在屏幕上。
        当作 read() 找不到目标时的兜底。
        """
        if not self.win:
            if not self.connect():
                return []
        try:
            return self._dump(self.win, max_nodes=max_nodes)
        except Exception:
            return []

    def maximize(self):
        """
        把浏览器窗口最大化。

        不开这一下，网格很可能有一大半在屏幕外：UIA 照样给出整份坐标，
        但读像素会 GetPixel failed，点击也点不到。
        最大化之后可视面积才够，剩下的交给滚动。
        """
        try:
            hwnd = int(self.win.NativeWindowHandle)
        except Exception:
            return False
        if not _safe_target(hwnd):
            return False
        try:
            # SW_MAXIMIZE = 3
            ctypes.windll.user32.ShowWindow(hwnd, 3)
            time.sleep(0.6)
            return True
        except Exception:
            return False

    def foreground_is_ours(self):
        """前台窗口是不是我们自己。"""
        try:
            return ctypes.windll.user32.GetForegroundWindow() == int(self.win.NativeWindowHandle)
        except Exception:
            return False

    def bring_to_front(self, tries=3):
        """
        最大化 + 抢到前台，然后**确认**真的在前台。

        为什么必须确认：这个程序是真的在点鼠标。如果浏览器被游戏、全屏视频
        或者别的窗口盖着，点下去就是点在别人身上 —— 实测屏幕截图整体是
        #202430 这种深色，说明读到的根本不是网页。

        Windows 有前台锁，一次 SetForegroundWindow 常常被拒。这里连着试四种：
          1. SW_RESTORE + SW_MAXIMIZE
          2. 按一下 ALT 再 SetForegroundWindow（老办法，够用一半场景）
          3. AttachThreadInput 到当前前台线程 —— 对"前台属于别的线程"最有效
          4. 最小化再还原 —— 最能抢到前台的一招，代价是界面会闪一下
        """
        user32 = ctypes.windll.user32
        try:
            hwnd = int(self.win.NativeWindowHandle)
        except Exception:
            return False
        if not _safe_target(hwnd):
            return False

        def is_fg():
            try:
                return user32.GetForegroundWindow() == hwnd
            except Exception:
                return False

        for _ in range(max(1, tries)):
            if is_fg():
                return True

            try:
                user32.ShowWindow(hwnd, 9)      # SW_RESTORE
                user32.ShowWindow(hwnd, 3)      # SW_MAXIMIZE
            except Exception:
                pass
            time.sleep(0.15)
            if is_fg():
                return True

            try:
                user32.keybd_event(0x12, 0, 0, 0)     # ALT down
                user32.SetForegroundWindow(hwnd)
                user32.keybd_event(0x12, 0, 2, 0)     # ALT up
            except Exception:
                pass
            time.sleep(0.15)
            if is_fg():
                return True

            try:
                fg = user32.GetForegroundWindow()
                tid_fg = user32.GetWindowThreadProcessId(fg, None)
                tid_me = ctypes.windll.kernel32.GetCurrentThreadId()
                if tid_fg and tid_me and tid_fg != tid_me:
                    user32.AttachThreadInput(tid_me, tid_fg, True)
                    user32.SetForegroundWindow(hwnd)
                    user32.AttachThreadInput(tid_me, tid_fg, False)
            except Exception:
                pass
            time.sleep(0.20)
            if is_fg():
                return True

            try:
                user32.ShowWindow(hwnd, 6)      # SW_MINIMIZE
                time.sleep(0.20)
                user32.ShowWindow(hwnd, 9)      # SW_RESTORE
            except Exception:
                pass
            time.sleep(0.35)

        return is_fg()

    def activate(self):
        try:
            self.win.SetActive()
            self.win.SetFocus()
            return True
        except Exception:
            return False


# ══════════════════════════════════════════════════════════════════
#  文本 → 题目结构（按坐标重建）
# ══════════════════════════════════════════════════════════════════
OPT_RE = re.compile(r'^\s*([A-Ha-h])\s*[.、)．:：]\s*(.*)$')
BARE_LETTER_RE = re.compile(r'^\s*([A-Ha-h])\s*[.、)．:：]?\s*$')
QTYPE_RE = re.compile(r'(单选题|多选题|判断题|填空题)')
# 纯题型行，如 "1.【单选题】（2分）" / "（判断题）" —— 不能并进题干
QTYPE_LINE_RE = re.compile(
    r'^\s*[\d\s.、)）]*'
    r'[【（(]?\s*(单选|多选|判断|填空)题?\s*[】）)]?'
    r'\s*[（(]?\s*\d*\s*分?\s*[）)]?\s*$'
)

JUDGE_T = re.compile(r'^(正确|对|√|是|true)$', re.I)
JUDGE_F = re.compile(r'^(错误|错|×|否|false)$', re.I)

# 用来判断"这个 Document 是不是考试/作业页"
EXAM_HINT_RE = re.compile(r'提交作业|下一题|上一题|保存作业|总题数|交卷|总分数|第\d+部分|考试剩余时间')

# 知识点掌握度页（一堆方框的那页）的特征文本
MASTERY_HINT_RE = re.compile(r'知识点总数|平均掌握度|掌握度热力图|提升掌握度|遗漏点|薄弱点个数|免考个数')
# 点进某个知识点之后那张小测页的特征文本
MASTERY_EXAM_HINT_RE = re.compile(r'测试题目|答题卡|提升掌握度')
# 方框悬浮出来那个「提升掌握度」按钮。
# 文案随方框状态和课程版本变：做过的写「提升掌握度 / 去提升」，
# 没做过的（灰·未做）实测会写「去练习 / 开始练习 / 去学习」之类。
# 只认前一种的话，新号第一次跑会一个方框都打不开 —— 用户截图里就是这个。
OPEN_TILE_BTN_RE = re.compile(
    r'^\s*(提升掌握度|去提升|开始测试|开始答题|去答题'
    r'|去练习|开始练习|去做题|开始做题|去学习|开始学习)\s*$')
# 兜底：短、且带这些词的，也当开方框按钮（防文案再变）
OPEN_TILE_BTN_FUZZY_RE = re.compile(r'(掌握度|练习|做题|答题|测试|学习)')
# 但页面上的图例/统计也带"掌握度"，绝不能被当成按钮点下去：
#   「掌握度热力图」「平均掌握度」「知识点总数」
_TILE_BTN_NOT_RE = re.compile(r'(热力图|总数|平均|图例|比例)')


def looks_like_open_btn(text, width, fuzzy_limit=360):
    """这段文字像不像"打开方框"的按钮。

    精确文案优先；认不出再看模糊条件（短 + 带关键词 + 不是图例）。
    """
    t = (text or '').strip()
    if not t or width <= 10:
        return False
    if OPEN_TILE_BTN_RE.match(t):
        return True
    if len(t) > 8:
        return False
    if _TILE_BTN_NOT_RE.search(t):
        return False
    return bool(OPEN_TILE_BTN_FUZZY_RE.search(t))


# 小测答完后用来退出的按钮（实测这页没有，得靠 Alt+←）
EXIT_BTN_RE = re.compile(r'^\s*(返回|返回列表|退出|关闭|完成|我知道了|结束)\s*$')
# 验证码。看到就停手，不硬冲
# 注意：这里**不能**写裸的「验证码」或 tcaptcha —— 腾讯那个 tcaptcha iframe
# 一直挂在 UIA 树里，Name 就是「验证码」，坐标 y=-999928（隐藏文档的标记）。
# 按文本匹配的话每一页都会被判成"有验证码"，整个模式第一步就停。
CAPTCHA_HINT_RE = re.compile(
    r'请完成安全验证|拖动滑块|滑动验证|请按住滑块|人机验证|请完成验证|点击完成验证|验证失败')


def is_offscreen(it, limit=-10000):
    """UIA 里隐藏/离屏节点会带一个夸张的负坐标（实测 -999928）。"""
    return it.get('y', 0) < limit or it.get('cy', 0) < limit


def looks_like_exam(items):
    """页面里有没有作业/考试页的特征文本。用来挡住"对着聊天窗口乱点"。"""
    return any(EXAM_HINT_RE.search(it['text']) for it in items)


def looks_like_mastery(items):
    """是不是那页「知识点掌握度」——顶部有 114 知识点总数 / 掌握度热力图。"""
    hits = sum(1 for it in items if MASTERY_HINT_RE.search(it['text']))
    return hits >= 2


def looks_like_mastery_exam(items):
    """是不是某个知识点点进去之后的那个小测页。"""
    texts = [it['text'] for it in items]
    if not any(MASTERY_EXAM_HINT_RE.search(t) for t in texts):
        return False
    # 小测页一定有题干或答题卡；只有个"提升掌握度"按钮的，是列表页的悬浮框
    return any(QTYPE_RE.search(t) for t in texts) or any(t.strip() == '答题卡' for t in texts)


def has_captcha(items):
    """
    页面上真的冒出验证码了吗。看到就停手，别硬冲。

    必须排掉离屏节点：腾讯验证码的 iframe（tcaptcha_iframe_dy）**常驻**在树里，
    Name 是「验证码」、坐标 y=-999928。第一次实点就是被它拦下的 ——
    日志显示"出现验证码"，但其实方框列表干干净漄，什么都没弹。
    """
    for it in items:
        if is_offscreen(it):
            continue
        if it.get('w', 0) <= 0 or it.get('h', 0) <= 0:
            continue
        if CAPTCHA_HINT_RE.search(it['text']):
            return True
    return False


# 只有字母+标点、没有内容的节点，例如 "A." / "A、" / "B"
LETTER_ONLY_RE = re.compile(r'^\s*([A-Ha-h])\s*[.、)．:：]?\s*$')

# 页面框架文字：标题栏、面包屑、标签页、页脚、导航。
# 它们和题目在同一个文档树里，y 坐标可能离题目很近 ——
# 实测被拼进题干造成「题干变成一串导航文字」，然后按题干定位永远失败，
# 日志里表现为「✗ 滚不到这道题」。识别题干时必须把它们排除。
CHROME_TEXT_RE = re.compile(
    r'(任务作答详情|在线学堂|智慧树|个人\s*[-—]|和另外\s*\d+\s*个页面'
    r'|Copyright|ICP备|沪公网安|电子营业执照|AI助手|收藏'
    r'|第[一二三四五六七八九十\d]+章.*(作业|练习|测验)$)')

# 会把整行子节点文本拼成自己名字的"容器"类控件。
# 它们和逐字节点是重复的，且矩形是整行宽 —— 拿中心点去点会落到右半边空白。
CONTAINER_CLS = {
    'ListItemControl', 'DataItemControl', 'TreeItemControl',
    'GroupControl', 'TabItemControl',
}

# 前端容器把自己的 class/id 暴露成 UIA Name 的形状：checkbox-group、el-radio、flow-ai-assistant。
# 这类东西绝不能当题干 —— 实测把 "checkbox-group" 当题干喂给 AI，它只能把六个选项全勾上。
# 中文题干、数字开头（1937年）、带空格的句子都不会命中这条。
DOM_ID_RE = re.compile(r'^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)+$')

# 页面上那些不是题目的文案
UI_NOISE_RE = re.compile(r'^\s*(已作答|未作答|客观题|主观题|答题卡|测试题目|上一题|下一题|'
                         r'提交|保存|返回|收起|展开|查看)')
CJK_RE = re.compile(r'[\u4e00-\u9fff]')


def looks_like_real_stem(text):
    """
    题干得像个题目：够长、含足够中文、不是 UI 文案、不是 DOM 标识。

    这是"叫停"用的：拿不准就别答。上一版把 checkbox-group 当题干喂给 AI，
    它把六个选项全勾上了 —— 这种错比空着更糟，因为看上去程序很笃定。
    """
    t = (text or '').strip()
    if len(t) < 6:
        return False
    if DOM_ID_RE.match(t):
        return False
    if UI_NOISE_RE.match(t):
        return False
    cjk = len(CJK_RE.findall(t))
    if cjk >= 4 and cjk / max(len(t), 1) >= 0.25:
        return True
    # 英文题（大学英语之类）也别一棍子打死：得像个句子 —— 够长、有空格
    if len(t) >= 15 and ' ' in t:
        return True
    return False


def merge_option_parts(items, same_row=20, max_dx=420):
    """
    智慧树的选项在 UIA 里常被拆成两个节点：
        (712,547) "A."       ← 只有字母
        (740,547) "2016年"   ← 内容单独一个节点
    不合并的话 label 是空的，答案根本没法映射。

    做法：每个纯字母节点，在同一行右侧找最近的文本节点，拼成 "A. 2016年"。
    点击坐标用【内容节点】的中心，比点字母更容易命中选项。
    """
    letters = [it for it in items if LETTER_ONLY_RE.match(it['text'])]
    if not letters:
        return items                      # 本来就是完整的，不用处理

    consumed = set()                      # 被当成内容合并掉的节点
    merged = []

    for L in letters:
        m = LETTER_ONLY_RE.match(L['text'])
        letter = m.group(1).upper()
        cands = [
            it for it in items
            if it is not L
            and id(it) not in consumed
            and abs(it['y'] - L['y']) <= same_row          # 同一行
            and 0 < it['x'] - L['x'] <= max_dx             # 在右侧不远处
            and not LETTER_ONLY_RE.match(it['text'])       # 不是另一个字母节点
            and not QTYPE_LINE_RE.match(it['text'].strip())
        ]
        if not cands:
            continue
        cands.sort(key=lambda it: it['x'])
        content = cands[0]
        consumed.add(id(content))
        merged.append({
            'text': f"{letter}. {content['text']}",
            'cls': 'MergedOption',
            'x': L['x'], 'y': L['y'],
            'w': content['x'] + content['w'] - L['x'],
            'h': max(L['h'], content['h']),
            'cx': content['cx'], 'cy': content['cy'],
        })

    out = [it for it in items
           if id(it) not in consumed and not LETTER_ONLY_RE.match(it['text'])]

    # 容器节点去重：Element-UI 之类的行容器会把自己的无障碍名字拼成
    # "A.人民安全"，和上面拼出来的 MergedOption 重复；它的宽度是整行，
    # 用它的中心点去点会落到选项文字右边的空白处（点了没反应）。
    if merged:
        rows = [(m['text'][:1].upper(), m['y']) for m in merged]

        def _container_dup(it):
            if it['cls'] not in CONTAINER_CLS:
                return False
            mm = OPT_RE.match(it['text'])
            if not mm:
                return False
            letter = mm.group(1).upper()
            return any(letter == l and abs(it['y'] - y) <= same_row * 2
                       for l, y in rows)

        out = [it for it in out if not _container_dup(it)]

    out.extend(merged)
    return out


def group_questions(items, row_gap=120, stem_max_gap=420):
    """
    把扁平文本按坐标重建成题目。
    row_gap:       同组选项之间的最大纵向间距
    stem_max_gap:  题干与首个选项之间的最大纵向间距
    """
    # 0. 先把被拆开的 "A." / "内容" 合并回来
    items = merge_option_parts(items)

    # 1. 收集选项候选（"A. xxx"）
    opts = []
    for it in items:
        m = OPT_RE.match(it['text'])
        if not m:
            continue
        letter = m.group(1).upper()
        label = m.group(2).strip()
        if len(it['text']) > 400:      # 太长的不像选项
            continue
        opts.append({
            'letter': letter, 'label': label,
            'x': it['x'], 'y': it['y'], 'h': it['h'], 'w': it['w'],
            'cx': it['cx'], 'cy': it['cy'],
        })

    if not opts:
        # 页面上的选项没有 "A. xxx" 字母前缀（实测：智慧树考试页用的是
        # RadioButtonControl + 纯文本「对 / 错」），走另一条路
        return _fallback_questions(items)

    # 2. 按 y 排序并分组
    opts.sort(key=lambda o: (o['y'], o['x']))
    groups, cur = [], []
    for o in opts:
        if cur and (o['y'] - cur[-1]['y'] > row_gap or o['letter'] == 'A'):
            if cur:
                groups.append(cur)
            cur = [o]
        else:
            cur.append(o)
    if cur:
        groups.append(cur)

    # 3. 每组找题干
    questions = []
    for g in groups:
        if len(g) < 2:
            continue
        first_y = g[0]['y']
        # 组内去重：同一 letter 可能同时存在"容器节点"和"精确文本节点"，
        # 取宽度最小的那个 —— 它的中心点最贴近真实文字，点了才真的命中。
        by_letter = {}
        for o in g:
            prev = by_letter.get(o['letter'])
            if prev is None or o['w'] < prev['w']:
                by_letter[o['letter']] = o
        g = sorted(by_letter.values(), key=lambda o: o['letter'])

        # 候选题干：在选项上方、距离合理、较长、不是选项
        # 必须排掉容器节点和 DOM 标识 —— 否则 "checkbox-group" 会被当题干
        cands = [
            it for it in items
            if it['y'] < first_y - 4
            and first_y - it['y'] < stem_max_gap
            and len(it['text']) > 6
            and it['cls'] not in CONTAINER_CLS
            and not DOM_ID_RE.match(it['text'].strip())
            and not OPT_RE.match(it['text'])
            and not QTYPE_RE.fullmatch(it['text'].strip())
        ]
        cands.sort(key=lambda it: it['y'])

        stem = ''
        if cands:
            # 从最近的一行开始，跳过纯题型/分值行（"1.【单选题】（2分）"），
            # 否则题号会混进题干，污染 AI 提示词和题库 key
            # 同时排掉页面框架文字（标题/面包屑/标签页/页脚）——
            # 实测它们被拼进题干后，按题干定位永远失败，
            # 日志里表现为「✗ 滚不到这道题」。
            usable = [it for it in cands
                      if not QTYPE_LINE_RE.match(it['text'].strip())
                      and not CHROME_TEXT_RE.search(it['text'])]
            if usable:
                closest = usable[-1]
                stem = closest['text']
                idx = usable.index(closest)
                # 题干常被 UIA 拆成多行：往上拼，但**最多 2 行**。
                # 以前只判 y 间距不判行数，一路往上拼到标题栏，
                # 拼出一串"任务作答详情…第三章问题求解与算法作业…"。
                joined = 0
                for j in range(idx - 1, -1, -1):
                    prev = usable[j]
                    if QTYPE_LINE_RE.match(prev['text'].strip()):
                        break
                    if CHROME_TEXT_RE.search(prev['text']):
                        break
                    if closest['y'] - prev['y'] < 60 and len(stem) < 40 and joined < 2:
                        stem = prev['text'] + ' ' + stem
                        joined += 1
                    else:
                        break

        if len(stem) < 5:
            continue

        # 题型
        qtype = 'single'
        head = stem
        # 用组上方最近的题型标记
        type_marks = [it for it in items
                      if first_y - it['y'] < stem_max_gap and it['y'] < first_y
                      and QTYPE_RE.search(it['text']) and len(it['text']) < 40]
        if type_marks:
            type_marks.sort(key=lambda it: it['y'])
            head = type_marks[-1]['text'] + ' ' + stem
        if '多选' in head:
            qtype = 'multi'
        elif '判断' in head:
            qtype = 'judge'
        elif '填空' in head:
            qtype = 'blank'
        elif len(g) == 2 and all(JUDGE_T.match(o['label']) or JUDGE_F.match(o['label']) for o in g):
            qtype = 'judge'

        # 清掉题干开头的题号 / 分值 / 题型标记
        clean_stem = _clean_stem(stem)

        # 最后一道闸：题干读歪了就整题丢掉。
        # 宁可空着（0 分），也不要把垃圾喂给 AI 换一个"自信的错答案"。
        if not looks_like_real_stem(clean_stem):
            continue

        questions.append({
            'stem': clean_stem.strip(),
            'key': norm(clean_stem),
            'type': qtype,
            'options': g,
            'top': g[0]['y'],
        })

    questions.sort(key=lambda q: q['top'])
    return questions


# ══════════════════════════════════════════════════════════════════
#  没有 "A. xxx" 字母前缀的选项（智慧树考试页实测就是这样）
# ══════════════════════════════════════════════════════════════════
OPTION_CTRL_PREFIX = ('RadioButton', 'CheckBox')


def _clean_stem(text):
    """去掉题干开头的题号 / 分值 / 题型标记。"""
    s = text
    s = re.sub(r'^\s*\d+\s*[.、)）]\s*', '', s)                       # "1." "3、"
    s = re.sub(r'^\s*【\s*(单选|多选|判断|填空)题?\s*】\s*', '', s)      # "【单选题】"
    s = re.sub(r'^\s*[（(]\s*(单选|多选|判断|填空)题?\s*[)）]\s*', '', s)  # "（单选题）"
    s = re.sub(r'^\s*[（(]\s*\d+(?:\.\d+)?\s*分\s*[)）]\s*', '', s)     # "（2分）"
    s = s.replace('（单选题）', '').replace('（多选题）', '')
    s = s.replace('（判断题）', '').replace('（填空题）', '')
    return re.sub(r'\s+', ' ', s).strip()


def _pick_stem(items, first_opt_y, left_limit, max_gap=520):
    """
    从选项上方挑题干：y 最近的、够长的、在左栏的 TextControl。

    left_limit 很重要 —— 页面右侧常挂着答题卡（1..5 的小方块）和
    "客观题 / 已作答" 之类的状态文案，不划范围会被当成题干。
    """
    cands = [
        it for it in items
        if it['y'] < first_opt_y - 4
        and first_opt_y - it['y'] < max_gap
        and len(it['text']) >= 6
        and not DOM_ID_RE.match(it['text'].strip())
        and it['cls'] == 'TextControl'
        and it['x'] < left_limit
        and not QTYPE_LINE_RE.match(it['text'].strip())
    ]
    if not cands:
        return ''
    cands.sort(key=lambda it: (it['y'], it['x']))
    main = cands[-1]
    stem = main['text']
    # 题号常被 UIA 拆成单独节点（"3、" @x=105 / 正文 @x=136），同一行左侧接上
    left_parts = [
        it for it in cands
        if it is not main
        and abs(it['y'] - main['y']) <= 8
        and it['x'] + it['w'] <= main['x'] + 8
    ]
    left_parts.sort(key=lambda it: it['x'])
    for it in left_parts:
        if it['text'] not in stem:
            stem = it['text'] + ' ' + stem
    return stem


def _pick_qtype_mark(items, first_opt_y, max_gap=320):
    marks = [
        it for it in items
        if it['y'] < first_opt_y
        and first_opt_y - it['y'] < max_gap
        and QTYPE_RE.search(it['text'])
        and len(it['text']) < 40
    ]
    if not marks:
        return ''
    marks.sort(key=lambda it: it['y'])
    return marks[-1]['text']


def _fallback_questions(items):
    """
    选项没有字母前缀时的兜底：

        判断题                        ← 题型标记
        3、 网络、人工智能…（ ）。      ← 题干（题号常单独一个节点）
        ○ 对                          ← RadioButtonControl，名字就是"对"
        ○ 错

    优先用 RadioButton / CheckBox 控件本身（UIA 原生控件，最可靠），
    按 y 排下来分配 A/B/C/D。这个页面右侧还有答题卡 "1 2 3 4 5"，
    纯按"短文本"去猜一定会把它们当选项 —— 所以必须有控件才走这里。
    """
    ctrls = [it for it in items if it['cls'].startswith(OPTION_CTRL_PREFIX)]
    if not ctrls:
        return []

    ctrls.sort(key=lambda it: (it['y'], it['x']))
    picked, seen = [], set()
    for c in ctrls:
        key = (norm(c['text']), round(c['y'] / 12))
        if key in seen:
            continue
        seen.add(key)
        picked.append(c)

    if len(picked) < 2:
        return []

    options = []
    for i, c in enumerate(picked):
        options.append({
            'letter': chr(65 + i),
            'label': norm(c['text'])[:80],
            'x': c['x'], 'y': c['y'], 'h': c['h'], 'w': c['w'],
            'cx': c['cx'], 'cy': c['cy'],     # 点圆圈本身最稳
        })

    first_y = options[0]['y']

    # 题型：题型标记说了算，没有标记就看控件类型
    has_check = any(c['cls'].startswith('CheckBox') for c in picked)
    mark = _pick_qtype_mark(items, first_y)
    if '多选' in mark:
        qtype = 'multi'
    elif '判断' in mark:
        qtype = 'judge'
    elif '单选' in mark:
        qtype = 'single'
    elif has_check:
        qtype = 'multi'
    elif len(options) == 2 and all(
            JUDGE_T.match(o['label']) or JUDGE_F.match(o['label']) for o in options):
        qtype = 'judge'
    else:
        qtype = 'single'

    left_limit = min(o['x'] for o in options) + 400
    stem = _pick_stem(items, first_y, left_limit)
    clean = _clean_stem(stem)
    if not looks_like_real_stem(clean):
        return []

    return [{
        'stem': clean,
        'key': norm(clean),
        'type': qtype,
        'options': options,
        'top': first_y,
    }]


# ══════════════════════════════════════════════════════════════════
#  答题
# ══════════════════════════════════════════════════════════════════
def build_prompt(q, reasoning=False):
    type_name = {'single': '单选题', 'multi': '多选题',
                 'judge': '判断题', 'blank': '填空题'}.get(q['type'], '单选题')

    if q['type'] == 'blank':
        base = f"你在做大学课程的填空题。\n\n题目：{q['stem']}\n\n"
        if reasoning:
            return base + ("先简短分析考点，然后最后一行单独写：ANSWER: 答案（多个空用 | 分隔）")
        return base + ("要求：多个空按顺序用 | 分隔。只输出答案本身，不要解释、不要题号、不要引号。"
                       "\n无法确定时只输出 UNKNOWN。")

    opts = '\n'.join(f"{o['letter']}. {o['label']}" for o in q['options'])
    rule = {
        # 以前这里写的是"全选几乎总是错的"。查了 916 条作答记录发现不成立：
        # 这门课「包括/哪些」这类题，四个选项往往都属于要点（实测全选占 12%，
        # 抽出来的题干看下来基本都是真全选）。那条规则会压着模型少选。
        'multi': ('这是多选题。正确选项可能只有 2 个，也可能**全部都是**。\n'
                  '遇到「包括」「哪些」「体现在」这类题，如果每个选项都属于题干范围，'
                  '就该全选 —— 不要因为"全选看起来可疑"而故意漏掉一个。\n'
                  '但也不要无脑全选：逐项核对，有一项明显不属于题干范围就排除它。\n'
                  '输出所有正确选项的字母，连写、不要空格逗号（例如 ABD）。'),
        # 判断题按语义答，不按字母答 —— 选项顺序可能是 A.对/B.错，也可能反过来
        'judge': ('这是判断题。若题干说法**正确**，输出 T；若说法**错误**，输出 F。\n'
                  '注意：不要输出选项字母，因为选项顺序不固定（A 可能是「对」也可能是「错」）。'),
    }.get(q['type'], '这是单选题。输出唯一正确选项的字母（例如 A）。')

    if reasoning:
        # 这道题往往考教材的精确表述，让模型先做排除再结论
        return (f"你在解答一道中国高校思想政治/国家安全教育课程的{type_name}。\n\n"
                f"题目：{q['stem']}\n\n选项：\n{opts}\n\n{rule}\n\n"
                f"作答方法：\n"
                f"1. 抓住题干里的限定词：范围（哪些/不包括）、主体（谁）、时间、因果方向\n"
                f"2. 逐项核对，警惕偷换概念、扩大或缩小范围、因果倒置、绝对化表述\n"
                f"3. 对政治类题目，优先选择与官方表述（如《总体国家安全观》原文）一致的选项\n"
                f"4. 排掉自相矛盾或明显违背常识的选项\n\n"
                f"用一到两句话说明判断依据，然后最后一行单独输出：\n"
                f"ANSWER: 答案\n"
                f"（选择题填字母如 B；判断题填 T 或 F。这一行不能省略，别写别的）")

    return (f"你在解答一道大学课程的{type_name}。\n\n题目：{q['stem']}\n\n选项：\n{opts}\n\n{rule}\n\n"
            f"严格要求：只输出答案字母，不要任何解释、标点、空格或多余文字。无法确定时只输出 UNKNOWN。")


def parse_answer(text):
    raw = str(text or '').strip()
    if not raw:
        return ''

    # 优先解析显式标记（reasoning 模式会输出 "ANSWER: B"）
    m = re.search(r'ANSWER\s*[:：]\s*([A-H]{1,8}|UNKNOWN|T)', raw, re.I)
    if m:
        v = m.group(1).upper()
        return '' if v == 'UNKNOWN' else v

    if re.search(r'UNKNOWN|无法确定|不确定|无法判断', raw, re.I):
        return ''

    # 判断题的语义答案：单独一个 T / F
    bare = raw.strip().strip('.*`"\'').upper()
    if bare in ('T', 'F'):
        return bare

    cleaned = re.sub(r'答案|选项|应选|选择', ' ', raw)
    tokens = [t for t in re.split(r'[^A-Za-z]+', cleaned.upper()) if t]
    letters = [t for t in tokens if re.fullmatch(r'[A-H]{1,8}', t)]
    if letters:
        return letters[-1]
    if re.search(r'不正确|不对|错误|×|^错', raw):
        return 'F'
    if re.search(r'正确|√|^对|^是', raw):
        return 'T'
    return ''


def vote_winner(votes, order):
    """多数票胜出；平票时取先出现的那个"""
    if not votes:
        return None
    return max(order, key=lambda k: (votes[k], -order.index(k)))


def pick_mappable(votes, order, q):
    """
    在一批候选答案里挑一个能真正落到选项上的。

    投票本身不看选项长什么样。实测踩到：一道 5 选项（A-E）题，两次采样
    分别给出 `T` 和 `ABCDE`，平票取了 T —— 然后 targets_for 找不到 T，
    整个题被跳过，20% 的分白丢。答案没错，是候选挑错了。
    """
    if not votes:
        return None
    ranked = sorted(order, key=lambda k: (votes[k], -order.index(k)), reverse=True)
    for cand in ranked:
        if targets_for(q, cand):
            return cand
    return None


def normalize_bank(raw):
    """
    把磁盘上的题库键归一化。

    **@fp 指纹键不能走 norm()** —— norm 会把 '@' 当标点删掉，
    "题干@fp" 就变成 "题干fp"，和 solve() 里拼的 k+FP_SUFFIX 对不上，
    指纹永远取不到，等于白存。
    """
    out = {}
    for k, v in (raw or {}).items():
        sk = str(k)
        if sk.endswith(FP_SUFFIX):
            out[norm(sk[:-len(FP_SUFFIX)]) + FP_SUFFIX] = v
        else:
            out[norm(sk)] = v
    return out


class Solver:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log          # GUI 传自己的日志回调进来，print 在无控制台时会丢
        self.bank = {}
        self.cache = {}
        self.stats = {'bank': 0, 'ai': 0, 'miss': 0, 'unmap': 0}
        # 中转返回 402 时置 True —— 上层看到就整个停手，
        # 否则会把剩下几十个方框全空跑一遍，每个都报一次"额度用完"。
        self.quota_exhausted = False
        path = resolve_side_file(cfg.get('bank_path'), 'bank.json')
        if path and os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
                self.bank = normalize_bank(raw)
            except Exception as e:
                self.log(f'⚠ 题库载入失败: {e}')

    def remember_answers(self, pairs):
        """
        把交卷后抄到的标准答案写进题库并落盘。

        pairs: [(题干, 'B'), ...] 或 [(题干, ('对',)), ...]（判断题已换算成文本）

        返回**新增/更新**的条数。已有条目如果值一样就跳过，不一样就覆盖 ——
        后交的卷比先前的推测更可信。
        """
        if not pairs:
            return 0
        added = 0
        for stem, ans in pairs:
            k = norm(stem)
            if not k:
                continue
            if self.bank.get(k) == ans:
                continue
            self.bank[k] = ans
            added += 1
        if added:
            self.save_bank()
        return added

    def remember_fingerprint(self, q, ans):
        """
        作答成功后记下"这条答案对应哪些选项内容"。

        solve() 命中题库时会比对它：内容变了（选项重排）就放弃题库改问 AI。
        以前只存字母，遇到智慧树这种"选项随机排列"的站会静默答错。
        """
        try:
            k = q.get('key')
            if not k or not ans:
                return False
            fp = answer_fingerprint(ans, q)
            if not fp:
                return False
            if self.bank.get(k + FP_SUFFIX) == fp:
                return False
            self.bank[k + FP_SUFFIX] = fp
            return True
        except Exception:
            return False

    def save_bank(self, cfg=None):
        """题库落盘。先写临时文件再替换，避免写一半断电把题库弄坏。"""
        cfg = cfg or self.cfg
        path = resolve_side_file(cfg.get('bank_path'), 'bank.json')
        if not path:
            return False
        try:
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.bank, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            return True
        except Exception as e:
            self.log(f'⚠ 题库保存失败: {e}')
            return False

    def audit_bank(self, verbose=True):
        """
        题库自检：直接读**原始 JSON** 逐条检查，不看已归一化的 self.bank。

        为什么必须读原始文件：加载时 `{norm(k): v}` 会把空白键、非字符串键
        悄悄吞掉或合并，等到 self.bank 里已经看不出问题了。

        检查项：
          · 键为空 / 太短（<6 字）—— 大概率是某段说明文字被当成题干
          · 值不是字符串 / 格式不对 —— 脏数据
          · 字母超出 A-H
        返回 (总条数, [(键, 值, 原因), ...])
        """
        path = resolve_side_file(self.cfg.get('bank_path'), 'bank.json')
        raw = {}
        try:
            if path and os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
        except Exception as e:
            self.log(f'⚠ 读不了题库: {e}')
            return 0, []
        if not isinstance(raw, dict):
            self.log(f'⚠ 题库顶层不是对象（是 {type(raw).__name__}）')
            return 0, []

        bad = []
        for k, v in raw.items():
            # 指纹条目（"题干@fp": "选项内容"）是另一套语义，单独校验
            if str(k).endswith(FP_SUFFIX):
                if not isinstance(v, str) or not v.strip():
                    bad.append((str(k), v, '指纹值为空或不是字符串'))
                continue
            reason = ''
            nk = norm(str(k)) if k is not None else ''
            if not nk:
                reason = '键归一化后为空'
            elif len(nk) < 6:
                reason = f'键太短（归一化后 {len(nk)} 字）'
            elif not isinstance(v, str):
                reason = f'值不是字符串（{type(v).__name__}）'
            elif v not in ('对', '错') and not re.fullmatch(r'[A-H]{1,8}', v):
                reason = f'值格式不对（{v!r}）'
            if reason:
                bad.append((str(k), v, reason))

        if verbose:
            self.log(f'题库共 {len(raw)} 条，可疑 {len(bad)} 条')
            for k, v, why in bad[:20]:
                self.log(f'  · {k[:28]!r} = {v!r}  ← {why}')
            if len(bad) > 20:
                self.log(f'  … 其余 {len(bad) - 20} 条略')
            self.log(f'文件：{path}')
        return len(raw), bad

    def drop_bad_entries(self, dry=False):
        """把自检发现的可疑条目从原始题库里删掉并存盘。返回删掉的条数。"""
        _total, bad = self.audit_bank(verbose=False)
        if dry or not bad:
            return 0
        path = resolve_side_file(self.cfg.get('bank_path'), 'bank.json')
        try:
            with open(path, 'r', encoding='utf-8') as f:
                raw = json.load(f)
        except Exception as e:
            self.log(f'⚠ 读不了题库: {e}')
            return 0
        if not isinstance(raw, dict):
            return 0
        # 删之前先备份，用户后悔了还能捞回来
        try:
            import shutil
            shutil.copy2(path, path + '.bak')
            self.log(f'已备份到 {os.path.basename(path)}.bak')
        except Exception as e:
            self.log(f'⚠ 备份失败（继续删）: {e}')

        bad_keys = {k for k, _v, _w in bad}
        removed = 0
        for k in list(raw.keys()):
            if k in bad_keys:
                raw.pop(k)
                removed += 1
        try:
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(raw, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception as e:
            self.log(f'⚠ 保存失败: {e}')
            return 0
        # 内存里那份也同步一下
        self.bank = normalize_bank(raw)
        return removed

    def solve(self, q):
        k = q['key']
        cache_key = (k, q['type'], tuple((o['letter'], norm(o['label'])) for o in q['options']))
        # 1. 缓存
        if cache_key in self.cache:
            return self.cache[cache_key], 'cache'
        # 2. 题库
        # 注意：题库里存的是**字母**。智慧树明确提示"选择题选项顺序为随机
        # 排列"，同一道题这次 B 是"对"、下次 B 可能是完全不同的内容 ——
        # 直接信字母会答错，而且错得毫无痕迹。
        # 两层校验：
        #   a) 字母在当前选项里存在（_answer_fits）
        #   b) 有指纹的话，比对"当时命中的选项内容"（answer_fingerprint）
        if k in self.bank:
            stored = self.bank[k]
            fp_saved = self.bank.get(k + FP_SUFFIX, '')
            fp_now = answer_fingerprint(stored, q) if fp_saved else ''
            if _answer_fits(stored, q) and (not fp_saved or fp_saved == fp_now):
                self.stats['bank'] += 1
                self.cache[cache_key] = stored
                return stored, '题库'
            # 对不上 → 不信题库，往下走 AI
            if fp_saved and fp_now and fp_saved != fp_now:
                self.log(f'    · 题库答案 {stored!r} 的选项内容变了（顺序重排过），'
                         f'这条不用，改问 AI')
            else:
                self.log(f'    · 题库里的答案 {stored!r} 与当前选项对不上，改问 AI')
        # 3. 模糊
        if len(k) >= 24:
            head = k[:24]
            for bk, bv in self.bank.items():
                if bk.startswith(head) and _answer_fits(bv, q):
                    self.stats['bank'] += 1
                    self.cache[cache_key] = bv
                    return bv, '题库(模糊)'
        # 4. AI（配好了才调 —— 首次启动向导没走完时这里直接跳过）
        if self.cfg['ai'].get('enabled') and not needs_ai_setup(self.cfg):
            a, votes = self._ask_ai_voted(q)
            if a:
                self.stats['ai'] += 1
                self.cache[cache_key] = a
                self._log(q, a, votes)

                # 采样分歧：这题本身就可能有两种说法，值得人工看一眼
                if len(votes) > 1:
                    detail = ' / '.join(f'{v}×{n}' for v, n in votes.items())
                    self.log(f'    ⚠ 采样不一致（{detail}）→ 取 {a}')

                # 多选题答成全选，几乎一定是题干没读对（实测过一次，稳错）
                every = ''.join(o['letter'] for o in q['options'])
                if q['type'] == 'multi' and len(every) >= 3 and a == every:
                    self.log(f'    ⚠ 多选题答成了全选 {a} —— 大概率题干读歪了，这题建议人工核对')
                return a, 'AI'
        self.stats['miss'] += 1
        return None, '未命中'

    def _ask_ai(self, q, temperature=0, reasoning=False):
        ai = self.cfg['ai']
        url, key, model = ai_endpoint(self.cfg)
        if not url:
            self.log('    ⚠ 没配置 AI 接口地址（config.json → ai.base_url / ai.relay_url）')
            return None
        body = {
            'model': model,
            'messages': [
                {'role': 'system',
                 'content': '你是严谨的答题引擎。严格按要求的格式输出，答案必须落在 ANSWER 行。'},
                {'role': 'user', 'content': build_prompt(q, reasoning=reasoning)},
            ],
            'temperature': temperature,
            'max_tokens': 220 if reasoning else 32,
            'stream': False,
        }
        headers = {'Content-Type': 'application/json'}
        if key:                      # author 模式没有 key，中转在服务端注入
            headers['Authorization'] = f'Bearer {key}'
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode('utf-8'),
            headers=headers,
            method='POST',
        )
        try:
            with urllib.request.urlopen(req, timeout=ai.get('timeout', 25)) as r:
                # 中转会把扣减后的剩余次数放在响应头里，顺手记下来
                live = r.headers.get('X-Quota-Left')
                if live is not None:
                    try:
                        _left = int(live)
                        QUOTA_LIVE['left'] = _left
                        # -1 = 作者码，无限，界面上显示 ∞
                        QUOTA_LIVE['master'] = _left < 0
                    except Exception:
                        pass
                j = json.loads(r.read().decode('utf-8'))
            content = j['choices'][0]['message']['content']
            self.last_raw = content
            return parse_answer(content)
        except urllib.error.HTTPError as e:
            detail = e.read().decode('utf-8', 'ignore')[:200]
            if e.code == 402:
                self.log('    ⛔ 额度用完了 —— 这个码的次数已经花完')
                self.log('       买新码，或者在向导里改成"用我自己的 key"')
                self.quota_exhausted = True
                QUOTA_LIVE['left'] = 0
            elif e.code == 401:
                self.log(f'    ⛔ 额度码无效（401）：检查有没有抄错')
            elif e.code == 503:
                self.log('    ⛔ 中转全站今日额度用完了，明天再试或用自己的 key')
            else:
                self.log(f'    ⚠ AI HTTP {e.code}: {detail[:160]}')
        except Exception as e:
            self.log(f'    ⚠ AI 失败: {e}')
        return None

    def _ask_ai_voted(self, q):
        """
        自洽采样：同一题问 N 次，取多数票。
        N=1 时退化为普通单次调用（temperature=0）。
        """
        ai = self.cfg['ai']
        samples = max(1, int(ai.get('samples', 1) or 1))
        reasoning = bool(ai.get('reasoning', False))
        temp = float(ai.get('sample_temperature', 0.7)) if samples > 1 else 0

        votes, order = {}, []
        for _ in range(samples):
            a = self._ask_ai(q, temperature=temp, reasoning=reasoning)
            if a:
                if a not in votes:
                    votes[a] = 0
                    order.append(a)
                votes[a] += 1
            if samples == 1:
                break
        if not votes:
            return None, {}

        win = vote_winner(votes, order)
        # 投票只看票数，不管这个答案能不能落到选项上。
        # 实测：一道 5 选项题两次采样给出 T 和 ABCDE，平票取了 T ——
        # targets_for 找不到 T，这题直接放弃，白丢一题的分。
        # 答案本身没错，是"取哪个候选"没考虑能不能点。
        alt = pick_mappable(votes, order, q)
        if alt and alt != win:
            self.log(f'    ↻ 投票首选 {win} 落不到选项上，改用 {alt}')
            win = alt
        return win, votes

    def _log(self, q, ans, votes):
        """记录每题的作答结果，方便事后核对哪题错了"""
        try:
            rec = {
                'time': time.strftime('%Y-%m-%d %H:%M:%S'),
                'type': q['type'],
                'stem': q['stem'],
                'options': [f"{o['letter']}. {o['label']}" for o in q['options']],
                'answer': ans,
                'votes': votes,
            }
            with open(os.path.join(app_dir(), 'ai_log.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════
#  映射答案 → 要点的选项
# ══════════════════════════════════════════════════════════════════
# 题库里的"内容指纹"键后缀：{"<题干>": "B", "<题干>@fp": "选项乙的内容"}
# 用来发现"选项被重排过"——智慧树明说选择题选项顺序随机，
# 只存字母下次就会指向别的内容。
FP_SUFFIX = '@fp'


def answer_fingerprint(ans, q):
    """
    记下"这条答案当时对应哪些选项内容"。

    为什么需要：智慧树明确提示「选择题选项顺序为随机排列」。
    题库只存字母的话，下次运行时同一个字母可能指向完全不同的事。
    只校验"字母存在"也挡不住 —— A/B 永远存在，只是内容换了。

    做法：把答案命中的那些选项的**内容**归一化后拼起来，存成指纹。
    命中题库时比对指纹，对不上就说明选项重排了，这条不能信。

    判断题的答案本身就是"对/错"语义，与字母位置无关，指纹天然稳定 ——
    但也照样记一份，防御题干被改成别的题。
    """
    try:
        if not ans:
            return ''
        hits = targets_for(q, ans)
        if not hits:
            return ''
        return '|'.join(norm(o.get('label') or '') for o in hits)
    except Exception:
        return ''


def _answer_fits(ans, q):
    """
    这条答案在当前这道题上说得通吗？

    用途：题库里存的是字母。智慧树明确提示「选择题选项顺序为随机排列」，
    所以同一道题下次运行时，同一个字母可能指向完全不同的内容。
    命中题库但不校验 = 稳定地答错，而且日志里看着像"题库命中"，很难发现。

    判定标准（宽松，只挡明显对不上的）：
      · 判断题：答案必须能按语义或字母映射到选项
      · 选择题：答案里的**每个**字母都得在当前选项里真实存在
    更严格的内容比对在 solve() 里用指纹做，见 answer_fingerprint。
    """
    try:
        if not ans:
            return False
        a = str(ans).strip()
        if not a:
            return False
        # 判断题：targets_for 内部会做语义/字母两种解析
        if q.get('type') == 'judge':
            return bool(targets_for(q, a))
        letters = re.sub(r'[^A-Ha-h]', '', a).upper()
        if not letters:
            return False
        have = {o['letter'] for o in (q.get('options') or [])}
        return all(ch in have for ch in letters)
    except Exception:
        return False


def targets_for(q, ans):
    a = str(ans).strip()
    if q['type'] == 'judge':
        up = a.upper()

        # 先认字母。判断题的 A/B 顺序是**随机**的 ——
        # 实测同一门课里既有 "A. 错 / B. 对"，也有 "A. 对 / B. 错"。
        # 以前把 'A' 硬当成"对"、'B' 硬当成"错"，模型一旦回字母就整体答反；
        # 日志里抓到的实例：选项 ['A. 错','B. 对']、答案 'A' —— 点成了"对"。
        bare = re.sub(r'[^A-Za-z]', '', a).upper()
        if (bare not in ('T', 'F') and 1 <= len(bare) <= 2
                and all(ch in 'ABCDEFGH' for ch in bare)):
            hits = [o for o in q['options'] if o['letter'] in bare]
            if hits:
                return hits

        # 再按语义（T/F/对/错/√/×）。
        # 这里**不能**放 'A'/'B' —— 那正是上面那个 bug 的来源。
        T = ['T', 'TRUE', '正确', '对', '√', '是', 'Y', 'YES']
        F = ['F', 'FALSE', '错误', '错', '×', '否', 'N', 'NO']
        want_t, want_f = up in T, up in F
        if not want_t and not want_f:
            return []
        out = []
        for o in q['options']:
            lb = o['label'].strip()
            if want_t and JUDGE_T.match(lb):
                out.append(o)
            if want_f and JUDGE_F.match(lb):
                out.append(o)
        return out

    letters = re.sub(r'[^A-Ha-h]', '', a).upper()
    if not letters:
        return []
    return [o for o in q['options'] if o['letter'] in letters]


# ══════════════════════════════════════════════════════════════════
#  点击
# ══════════════════════════════════════════════════════════════════
SPI_GETWORKAREA = 0x0030


class _RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


def work_area():
    """
    桌面工作区 (left, top, right, bottom)，已扣掉任务栏。

    注意：任务栏设成【自动隐藏】时，SPI_GETWORKAREA 返回的还是整块屏幕，
    这条信息就不可信了 —— 真正的坑在 taskbar_band()。
    """
    r = _RECT()
    if not ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
        return None
    return (r.left, r.top, r.right, r.bottom)


def taskbar_band():
    """
    返回任务栏实际会盖住/弹出时盖住的屏幕纵向区间 (y_top, y_bottom)，没有就 None。

    为什么要单独算：任务栏是自动隐藏的，鼠标一移到屏幕最底下它就会弹出来。
    如果目标控件的 y 正好落在那一条里，pyautogui 先移动光标 → 任务栏弹起 →
    点击落在任务栏上。页面收不到点击，但光标和坐标都是对的，表现就是
    "程序对着同一题无限重复点"。
    """
    u = ctypes.windll.user32
    hwnd = u.FindWindowW('Shell_TrayWnd', None)
    if not hwnd:
        return None
    r = _RECT()
    if not u.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    sh = u.GetSystemMetrics(1)
    top, h = r.top, r.bottom - r.top
    if h <= 0 or h > sh // 3:
        return None
    if top >= sh - 2:        # 自动隐藏：窗口停在屏幕外，touch 底边才弹出
        top = sh - h
    if top <= 0:             # 竖向任务栏，本程序不处理
        return None
    return (top, sh)


def in_dead_zone(y, margin=4):
    """y 是否落在"任务栏会盖住"的那条死区里。"""
    band = taskbar_band()
    if band:
        return y >= band[0] - margin
    wa = work_area()
    if wa:
        return y > wa[3] - margin
    return False


def screen_size():
    try:
        u = ctypes.windll.user32
        return u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    except Exception:
        return 1920, 1080


def on_screen(x, y):
    """
    坐标是否真的落在屏幕上。

    页面上被滚动到视口外的元素，UIA 会报一个超出屏幕的 y（实测 y=2220，
    而屏幕只有 1080 高）。这时候鼠标点下去要么打不到，要么被 pyautogui
    clamp 到屏幕边缘 —— 点错地方。
    """
    sw, sh = screen_size()
    return 0 <= x < sw and 0 <= y < sh


def find_control(reader, text, prefer=('RadioButton', 'CheckBox', 'Button')):
    """按名字找控件，优先可点的原生控件（RadioButton/CheckBox/Button）。"""
    fallback = None
    try:
        for ctrl, _d in auto.WalkControl(reader.doc, maxDepth=40):
            try:
                if norm(ctrl.Name) != text:
                    continue
                if any(ctrl.ControlTypeName.startswith(p) for p in prefer):
                    return ctrl
                if fallback is None:
                    fallback = ctrl
            except Exception:
                continue
    except Exception:
        pass
    return fallback


def uia_activate(ctrl):
    """用 UIA 直接激活一个控件（不经过鼠标）。返回用了哪种方式，失败返回空串。"""
    if ctrl is None:
        return ''
    for attr, call in (('GetSelectionItemPattern', 'Select'),
                       ('GetTogglePattern', 'Toggle'),
                       ('GetInvokePattern', 'Invoke')):
        try:
            getattr(ctrl, attr)().__getattribute__(call)()
            return attr.replace('Get', '').replace('Pattern', '').lower()
        except Exception:
            continue
    try:
        ctrl.Click(simulateMove=False)
        return 'click'
    except Exception:
        return ''


def find_button(reader, text):
    """兼容保留：现在统一走 find_control()（能找 RadioButton/CheckBox/Button）。"""
    return find_control(reader, text, prefer=('Button',))


def _stem_similarity(a, b):
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a[:40] == b[:40]:
        return 0.95
    return difflib.SequenceMatcher(None, a, b).ratio()


def locate_options_now(reader, q, threshold=0.72):
    """
    点之前重新读一次页面，找出"同一道题"各个选项【当前】的坐标。

    为什么需要：读完到点击之间隔着一次 AI 请求（最长 25s），这期间页面
    可能滚动、重排、弹窗，缓存的 cx/cy 就过期了。坐标本来就不是固定的 ——
    换个科目、题干长短不同、页面滚过一屏，位置全都会变。

    返回 {letter: (cx, cy)}；认不出这道题就返回 {}（调用方据此跳过，不乱点）。
    """
    try:
        live = group_questions(reader.read())
    except Exception:
        return {}
    if not live:
        return {}

    want = q.get('key') or q.get('stem', '')
    best, best_score = None, 0.0
    for cand in live:
        s = _stem_similarity(want, cand.get('key') or cand.get('stem', ''))
        if s > best_score:
            best, best_score = cand, s
    if best is None or best_score < threshold:
        return {}

    return {o['letter']: (o['cx'], o['cy']) for o in best['options']}


def ease_out_quad(progress):
    """平滑减速曲线；不依赖便携包中可选的 pytweening。"""
    return progress * (2 - progress)


class Clicker:
    def __init__(self, cfg):
        self.cfg = cfg
    def click(self, x, y):
        if self.cfg.get('fast_click'):
            pyautogui.moveTo(x, y, _pause=False)
            pyautogui.click(_pause=False)
            return
        if self.cfg.get('smooth_move', True):
            # 平滑移动，更像人操作
            pyautogui.moveTo(x, y, duration=random.uniform(0.12, 0.28),
                             tween=ease_out_quad)
        else:
            pyautogui.moveTo(x, y)
        time.sleep(random.uniform(0.05, 0.12))
        pyautogui.click()

    def click_option(self, opt):
        x = opt['cx'] + self.cfg.get('click_offset_x', 0)
        y = opt['cy']
        self.click(x, y)

    def hover(self, x, y, settle=0.45):
        """
        把鼠标移过去但不点。
        知识点方框的「提升掌握度」是 element-ui 的悬浮提示，
        只移动不点击也能出来；有些情况下它反而是点出来的。
        """
        if self.cfg.get('smooth_move', True):
            pyautogui.moveTo(x, y, duration=random.uniform(0.12, 0.26),
                             tween=ease_out_quad)
        else:
            pyautogui.moveTo(x, y)
        time.sleep(settle)


# ══════════════════════════════════════════════════════════════════
#  主流程
# ══════════════════════════════════════════════════════════════════
def probe_mode(cfg, log=print):
    """扫描当前页面并把看到的东西念出来。返回识别到的题数。"""
    reader = ScreenReader(cfg['browser_keyword'])
    if not reader.connect():
        log('❌ 没找到浏览器或页面内容')
        return 0
    log(f'✅ 已连接: {(reader.win.Name or "").replace(chr(0x200b), "")[:70]}')
    items = reader.read()
    log(f'读到 {len(items)} 个文本节点')

    if looks_like_mastery(items):
        lists = reader.read_lists()
        tiles = read_mastery_grid(reader, log=log)
        log(f'===== 这是知识点掌握度页：{len(lists)} 个列表，识别到 {len(tiles)} 个方框 =====')
        for lst in lists[:6]:
            log(f'  list[{lst["chapter"] or "?"}] → {len(lst["items"])} 项')
        if len(lists) > 6:
            log(f'  … 其余 {len(lists) - 6} 个列表略')
        for t in tiles[:24]:
            log(f'  [{t["index"]+1:3d}] {t["chapter"] or "?"} · {t["name"]}  @({t["cx"]},{t["cy"]})')
        if len(tiles) > 24:
            log(f'  … 其余 {len(tiles) - 24} 个略')
        if not tiles:
            log('⚠ 一个方框都没认出来 —— 多半是 read_lists 拿不到 ListItem（页面结构变了）')
        return len(tiles)

    if not looks_like_exam(items):
        log('⚠ 这页没有作业/考试的特征文本（提交作业 / 下一题 / 总题数 …），下面的识别结果别当真')

    qs = group_questions(items)
    log(f'===== 识别到 {len(qs)} 道题 =====')
    _w, _h = screen_size()
    off = 0
    for i, q in enumerate(qs, 1):
        log(f'[{i}] 题型={q["type"]}  题干: {q["stem"][:70]}')
        if not on_screen(_w // 2, q['top']):
            off += 1
        for o in q['options']:
            log(f'     {o["letter"]}. {o["label"][:56]}    @({o["cx"]},{o["cy"]})')
        # 选项的 x 本该基本一致。差得**很多**才说明抓到了整行宽的容器节点
        # （点击会落到文字右边的空白里）。
        # 注意别用"必须完全相同"：实测这一版智慧树的选项是
        # <label><input type=radio> A. 对</label>，圆圈和文字是两个节点，
        # UIA 读出来的 x 差 1~2px 是舍入噪声，拿它报警会把正常页面判成坏的。
        xs = sorted({o['cx'] for o in q['options']})
        if len(xs) > 1 and (xs[-1] - xs[0]) > 12:
            log(f'  ⚠ 选项 x 差得太大: {xs} —— 可能抓到整行容器，点之前先人工确认')

    if off:
        log(f'ℹ 其中 {off} 道题在视口外（长页面式）。')
        log('  用「长页面滚动」模式：它会逐题滚到视口再作答。')
        log('  用「常规考试」模式只能在当前一屏里做。')

    if not qs:
        log('前 40 个文本节点（排查用）:')
        for it in items[:40]:
            log(f'  ({it["x"]:5d},{it["y"]:5d}) [{it["cls"]:<18s}] {it["text"][:62]}')
    return len(qs)


def sleep_interruptible(seconds, should_stop=None, step=0.1):
    """分片 sleep，能被「停止」打断。返回 False 表示中途被叫停。"""
    remain = max(0.0, seconds)
    while remain > 0:
        if should_stop and should_stop():
            return False
        d = min(step, remain)
        time.sleep(d)
        remain -= d
    return not (should_stop and should_stop())


def run_loop(cfg, once=False, should_stop=None, log=print):
    """
    答题主循环 —— 命令行和 GUI 共用同一份。

    should_stop: 无参函数，返回 True 就尽快收手（GUI 的「停止」按钮）
    log:         一行一条的回调（GUI 把它接到日志窗）
    返回:        统计 dict
    """
    stop = should_stop or (lambda: False)
    empty = {'bank': 0, 'ai': 0, 'miss': 0, 'rounds': 0, 'stopped': False}

    reader = ScreenReader(cfg['browser_keyword'])
    if not reader.connect():
        log('❌ 连不上浏览器页面')
        return empty

    solver = Solver(cfg, log=log)
    clicker = Clicker(cfg)

    log(f'✅ 已连接 | 题库 {len(solver.bank)} 条 | AI {"开" if cfg["ai"]["enabled"] else "关"} '
        f'| {"干跑" if cfg["dry_run"] else "实点"}')

    if not preflight_quota(cfg, log=log):
        return empty

    # 安全闸：页面里必须有作业/考试的特征文本，否则不点。
    # 理由是识别器是启发式的 —— 换到聊天窗口、文档页上它照样能"认出"几道题，
    # 然后鼠标就会往那些地方点下去。
    if not looks_like_exam(reader.read()):
        log('⚠ 这个页面不像作业/考试页（没有"提交作业/下一题/总题数"这类特征）')
        if not cfg['dry_run']:
            log('✗ 实点模式已拒绝执行 —— 先切到题目页再点「扫描」确认')
            return empty
        log('  干跑继续，但下面识别出来的东西大概率是假题目')

    if not cfg['dry_run']:
        reader.activate()
        time.sleep(0.4)

    round_no = 0
    last_sig, same_rounds = None, 0
    stopped = False

    while True:
        if stop():
            log('⏹ 已停止')
            stopped = True
            break

        round_no += 1
        items = reader.read()
        if has_captcha(items):
            log('⚠ 出现验证码，已停止，请手动处理后重新开始')
            stopped = True
            break
        qs = group_questions(items)
        if not qs:
            log(f'第{round_no}轮: 本屏没有识别到题目，结束')
            break

        # 翻页后仍是同一批题时停止；不能把加载失败推断成最后一题。
        sig = tuple(q['key'][:80] for q in qs)
        if sig == last_sig:
            same_rounds += 1
            if same_rounds >= 1:
                log('⚠ 点「下一题」后题目没变，停止，不自动提交')
                break
        else:
            same_rounds = 0
            last_sig = sig

        log(f'─── 第 {round_no} 轮：{len(qs)} 题 ───')
        answered, stopped = answer_page(reader, clicker, solver, cfg, qs, stop, log)
        log(f'  本轮作答 {answered}/{len(qs)}')
        if stopped:
            break
        if cfg['dry_run'] or once:
            break

        # 翻页
        next_btn = find_next_button(items)
        if not next_btn:
            if cfg.get('auto_submit') and answered == len(qs):
                from zhs_chapters import finish_assignment
                submitted = finish_assignment(reader, clicker, cfg, stop, log)
                log('✅ 已确认提交成功' if submitted else '✗ 未确认提交成功，停止')
            else:
                log('没有可用的"下一题/下一页"按钮，结束')
            break
        log(f'  → 点"下一题" ({next_btn["cx"]},{next_btn["cy"]})')
        if not click_item(reader, clicker, next_btn, log):
            break
        if not sleep_interruptible(1.6, stop):
            log('⏹ 已停止')
            stopped = True
            break

    stats = {'bank': solver.stats['bank'], 'ai': solver.stats['ai'],
             'miss': solver.stats['miss'], 'rounds': round_no, 'stopped': stopped}
    log(f'合计: 题库 {stats["bank"]} · AI {stats["ai"]} · 未命中 {stats["miss"]}'
        + ('' if not stopped else ' · 被手动停止'))
    return stats


def run_mode(cfg, once=False, limit=None, should_stop=None):
    """按 config 里的 mode 分发。"""
    mode = (cfg.get('mode') or 'exam').strip().lower()
    if mode == 'chapters':
        from zhs_chapters import run_chapters
        return run_chapters(cfg, should_stop=should_stop)
    if mode == 'scroll':
        return run_scroll_loop(cfg, should_stop=should_stop)
    if mode in ('mastery', 'kp', '掌握度'):
        return run_mastery_loop(cfg, should_stop=should_stop, limit=limit)
    return run_loop(cfg, once=once, should_stop=should_stop)


def find_submit_anywhere(reader, items=None):
    """
    找页面上那个「提交作业 / 提交作答 / 交卷」的大按钮。

    「提交作答」是实测遇到的（istp-learning-center 的作业页），
    所以除了枚举文案，再加一条"含提交且很短"的兜底。
    """
    pat = re.compile(r'^\s*(提交作业|提交作答|提交答案|提交试卷|确认提交'
                     r'|提交|交卷|交卷并离开|提交并查看成绩)\s*$')
    fuzzy = re.compile(r'提交')
    pools = [items] if items is not None else []
    try:
        pools.append(reader.read())
    except Exception:
        pass
    try:
        pools.append(reader.read_window())
    except Exception:
        pass
    for pool in pools:
        cands = [it for it in (pool or [])
                 if pat.match(it['text'].strip()) and it.get('enabled', True)]
        if not cands:
            # 兜底：文字很短又带"提交"的，也算（防文案再变）
            cands = [it for it in (pool or [])
                     if (len(it['text'].strip()) <= 10 and it.get('enabled', True)
                         and fuzzy.search(it['text']))]
        if cands:
            # 提交按钮一般在最下面，取最靠下的
            cands.sort(key=lambda it: it['y'], reverse=True)
            return cands[0]
    return None


def scroll_question_into_view(reader, q, tries=8):
    """
    把某道题滚进视口，返回它**最新**的题目数据（拿不到就返回 None）。

    长页面式考试（所有题目渲染在同一页、没有「下一题」）必须这样处理：
    UIA 能读到全部题目的坐标，但视口外的坐标在屏幕外，点不到。
    一题一题滚过去，才能保证每次点击都落在真东西上。

    两个坑（都是实测踩出来的）：
      · 只按"在屏幕上半还是下半"判断方向不够 —— 题目在很上面时（y 是负数），
        滚一格还在上面；原来只滚 6 次就放弃，最后几题永远做不到。
        现在按**距离**决定一次滚几格，并且知道"滚到头了"就换方向。
      · 页面已经到顶/到底时再滚，坐标不会变。要能识别这点，
        否则会把 8 次机会全浪费在原地打转。
    """
    _w, h = screen_size()
    last_top = None
    stuck = 0

    def _vis(y):
        return on_screen(_w // 2, y) and not in_dead_zone(y)

    for attempt in range(max(1, tries)):
        live = locate_question_now(reader, q)
        if live is None:
            return None
        opts = live.get('options') or []
        if not opts:
            return live

        # 判定"这题整块都能点"：题干在视口里，且**所有选项**的 y 都在视口内。
        if _vis(live['top']) and all(_vis(o['cy']) for o in opts):
            return live

        top = live['top']
        # 滚到头了？上一轮滚完 top 没变 → 已经在边界，换方向或不滚了
        if last_top is not None and abs(top - last_top) < 3:
            stuck += 1
            if stuck >= 2:
                # 两轮都没动，说明这条路走到头，再滚也没用
                break
        else:
            stuck = 0
        last_top = top

        # 按距离决定滚多少：离视口越远滚得越多，但一次别超过 15 格
        if top < 0:
            down, dist = False, -top                  # 在上方，往上滚
        elif top > h - 80:
            down, dist = True, top - h + 80            # 在下方，往下滚
        else:
            # 题干在视口里但选项露不全，轻微往下滚一点点
            down, dist = True, 1
        notches = max(1, min(15, dist // 60 + 1))

        anchor = (_w // 2, int(h * 0.55))             # 避开右侧答题卡
        scroll_page(notches, down=down, at=anchor)
        park_mouse()

    # 最后一次尝试：可能刚好滚到位了
    live = locate_question_now(reader, q)
    if live is not None:
        opts = live.get('options') or []
        if _vis(live['top']) and all(_vis(o['cy']) for o in opts):
            return live
    return live


def locate_question_by_index(reader, known, q):
    """
    按"这道题在页面上的位置"重新定位。

    用途：题干被页面框架文字污染（拼进了标题/面包屑）之后，
    归一的 key 和页面再也对不上，按题干定位永远失败。
    但题目在页面上的**纵向位置**是稳定的 —— 用它兜底。

    ⚠ 不能靠"在 known 里按 key 找序号"：题干被污染时 known 里的 key
    同样已经不对了，那条路一样走不通。直接比 top。

    known: 上一次读到的那批题（用来估算位置关系）
    q:     要定位的那道题
    """
    try:
        items = reader.read()
    except Exception:
        return None
    qs = group_questions(items)
    if not qs:
        return None

    # 1) 位置最接近的那道 —— top 是页面绝对坐标，滚不滚都稳定
    best = min(qs, key=lambda c: abs(c['top'] - q['top']))
    if abs(best['top'] - q['top']) > 60:
        return None

    # 2) 选项数量也得对得上，防止认错成隔壁那道
    if len(best.get('options') or []) != len(q.get('options') or []):
        return None
    return best


def locate_question_now(reader, q):
    """
    按题干重新定位一道题（题干 + 各选项的最新坐标）。

    和 locate_options_now 的区别：这个连题干坐标一起返回，因为
    "这题在不在视口里"要看题干的 y。
    """
    want = norm(q.get('stem') or '')
    if not want or len(want) < 6:
        return None
    try:
        items = reader.read()
    except Exception:
        return None
    qs = group_questions(items)
    for cand in qs:
        if cand['key'] == q['key'] or norm(cand['stem']) == want:
            return cand
    # 退一步：前缀匹配（页面重排后题干可能被截断）
    head = want[:24]
    for cand in qs:
        if cand['key'].startswith(head):
            return cand
    return None


def run_scroll_loop(cfg, config_submit=None, should_stop=None, log=print):
    """
    长页面滚动式考试：所有题目在同一页，没有「下一题」，靠滚动往下做完。

    用户截图那种（istp-learning-center / mytask / taskDetails）就是这种：
    题目 1、2、3 一路往下排，右边是答题卡，最下面一个「提交作答」。

    流程：
      1. 读一遍页面，把能看到的题全部收集起来（UIA 给的是整棵文档树，
         视口外的题也在里面，但坐标在屏幕外、点不到）
      2. 逐个题目：滚到视口 → 重新定位 → 作答
      3. 滚到底后重新收集一遍（懒加载的题这时才出现），补做漏掉的
      4. 全部答完再点提交
    """
    stop = should_stop or (lambda: False)
    empty = {'bank': 0, 'ai': 0, 'miss': 0, 'rounds': 0, 'stopped': False,
             'questions': 0, 'answered': 0, 'complete': False}

    reader = ScreenReader(cfg['browser_keyword'])
    if not reader.connect():
        log('❌ 连不上浏览器页面')
        return empty

    solver = Solver(cfg, log=log)
    clicker = Clicker(cfg)
    log(f'✅ 已连接 | 题库 {len(solver.bank)} 条 | '
        f'AI {"开" if cfg["ai"]["enabled"] else "关"} | '
        f'{"干跑" if cfg["dry_run"] else "实点"}')
    log('📜 长页面模式：题目都在同一页，逐题滚动作答')

    if not preflight_quota(cfg, log=log):
        return empty

    items = reader.read()
    if has_captcha(items):
        log('⚠ 出现验证码，已停止')
        empty['stopped'] = True
        return empty

    if not cfg['dry_run']:
        reader.activate()
        time.sleep(0.4)
        scroll_page_top(reader)
        time.sleep(0.4)

    # ── 逐题做，做不成的回扫时补 ──
    # 关键教训：不能"处理过就记 done"。answer_page 可能一个选项都没点上
    # （滚动没到位、复核找不到题、点空了……），那时如果还记 done，
    # 这道题就永远跳过了 —— 用户看到的答题卡白块（19、26、27、36、37）
    # 就是这么来的。所以只把**真的点上了**的记进 answered。
    answered_keys = set()
    order_seen = []          # 按出现顺序的题干，用来出"还剩哪些"的清单
    answered_total = 0
    questions_total = 0
    tried = {}               # key -> 尝试次数

    for sweep in range(1, 4):        # 最多扫 3 遍，补漏掉的
        items = reader.read()
        qs = group_questions(items)
        if not qs:
            log(f'第 {sweep} 遍：没识别到题目')
            break

        for q in qs:
            if q['key'] not in order_seen:
                order_seen.append(q['key'])

        todo = [q for q in qs if q['key'] not in answered_keys]
        if not todo:
            log(f'第 {sweep} 遍：全部 {len(qs)} 题都已作答')
            break

        log(f'── 第 {sweep} 遍：{len(todo)} 题待做（本页共 {len(qs)} 题）──')
        for idx, q in enumerate(todo, 1):
            if stop():
                log('⏹ 已停止')
                empty['stopped'] = True
                break
            if getattr(solver, 'quota_exhausted', False):
                log('⛔ 额度用完，不再往下问了')
                empty['stopped'] = True
                break

            # 同一题总尝试次数封顶 3 次：够把偶发的"点空"补上，
            # 又不至于在一道永远点不上的题上无限耗时间。
            if tried.get(q['key'], 0) >= 3:
                log(f'  [{idx}] · 这题已经试过 3 次，不再试 | {q["stem"][:34]}')
                continue
            tried[q['key']] = tried.get(q['key'], 0) + 1
            questions_total += 1

            live = q if cfg['dry_run'] else scroll_question_into_view(reader, q)
            if live is None:
                # 按题干找不到时，退一步按"页面上的第几道题"找。
                # 题干被页面框架文字污染过一次，key 就对不上了，
                # 但题号（1. 2. 3.）通常还是准的。
                live = locate_question_by_index(reader, qs, q)
                if live is not None:
                    log(f'  [{idx}] ↻ 按题干没找到，改用题号定位到了')
            if live is None:
                log(f'  [{idx}] ✗ 滚不到这道题，留到下一遍 | {q["stem"][:40]}')
                continue

            stopped = False
            n = 0
            try:
                n, stopped = answer_page(reader, clicker, solver, cfg, [live],
                                         stop, log, index=idx, total=len(todo))
            except Exception as e:
                log(f'  [{idx}] ✗ 作答出错：{type(e).__name__}: {e}')
            if n:
                answered_total += n
                answered_keys.add(q['key'])
            else:
                log(f'  [{idx}] ⚠ 这题没点上，下一遍再试 | {q["stem"][:34]}')
            if stopped:
                empty['stopped'] = True
                break

        # 一遍扫完，滚回顶部准备下一遍（懒加载的题这时才出现）
        if empty['stopped'] or stop():
            break
        scroll_page_top(reader)
        park_mouse()

    # ── 收尾：把没答上的列清楚 ──
    missing = [k for k in order_seen if k not in answered_keys]
    if missing and not empty['stopped']:
        log(f'⚠ 还有 {len(missing)} 题没点上（答题卡上会是白块）：')
        for k in missing[:10]:
            log(f'    · {k[:40]}')
        if len(missing) > 10:
            log(f'    … 其余 {len(missing) - 10} 题略')

    # ── 提交 ──
    do_submit = cfg.get('auto_submit') if config_submit is None else config_submit
    if not empty['stopped'] and not cfg['dry_run'] and do_submit:
        btn = find_submit_anywhere(reader)
        if btn:
            log(f'→ 点「{btn["text"].strip()}」提交')
            if click_item(reader, clicker, btn, log):
                time.sleep(1.0)
                try:
                    from zhs_chapters import finish_assignment
                    ok = finish_assignment(reader, clicker, cfg, stop, log,
                                           solver=solver)
                    log('✅ 已确认提交成功' if ok else '✗ 未确认提交成功')
                    empty['complete'] = bool(ok)
                except Exception as e:
                    log(f'⚠ 提交确认出错：{type(e).__name__}: {e}')
        else:
            log('没有找到提交按钮，停下来（可能需要自己点提交）')

    empty['bank'] = solver.stats['bank']
    empty['ai'] = solver.stats['ai']
    empty['miss'] = solver.stats['miss']
    empty['answered'] = answered_total
    log(f'合计：{questions_total} 题 · 作答 {answered_total} · '
        f'题库 {empty["bank"]} · AI {empty["ai"]} · 未命中 {empty["miss"]}')
    if empty['complete']:
        log('✅ 这一趟做完了')
    elif empty['stopped']:
        log('⏹ 提前停止，没做完')
    else:
        log('⚠ 没做完：确认题目都答完后手动点提交')
    return empty


def find_next_button(items):
    pat = re.compile(r'^\s*(下一题|下一页|继续|下一页\s*>|>\s*)$')
    cands = [it for it in items if pat.match(it['text']) and it['w'] > 30]
    if not cands:
        return None
    # 有 enabled 的优先；全 disabled 说明真到最后一题了
    for it in cands:
        if it.get('enabled', True):
            return it
    return None


# ══════════════════════════════════════════════════════════════════
#  提交
# ══════════════════════════════════════════════════════════════════
SUBMIT_BTN_RE = re.compile(r'^\s*(提交|交卷|提交试卷|提交作业|交卷并查看.*|提交并查看.*)\s*$')
CONFIRM_BTN_RE = re.compile(r'^\s*(确定|确认|是|继续|提交|好的|ok)\s*$', re.I)


def find_submit_button(items):
    """页面上的「提交 / 交卷」按钮。优先 enabled 的，其次最靠上的那个。"""
    cands = [it for it in items
             if SUBMIT_BTN_RE.match(it['text'].strip()) and it['w'] > 20]
    if not cands:
        return None
    cands.sort(key=lambda it: (not it.get('enabled', True), it['y'], it['x']))
    return cands[0]


def click_item(reader, clicker, it, log=print):
    """
    点页面上的一个元素。

    三种情况要绕开鼠标：
      · 坐标在屏幕外（元素被滚到视口外，UIA 报了个超出屏幕的 y）
      · 落在任务栏死区（鼠标点会打到任务栏上）
      · 找不到对应控件就跳过，不硬点
    """
    text = it['text'].strip()
    x, y = it['cx'], it['cy']

    why = ''
    if not on_screen(x, y):
        why = '坐标在屏幕外'
    elif in_dead_zone(y):
        why = '落在任务栏死区'

    if why:
        log(f'  ⚠ ({x},{y}) {why}，改用 UIA 激活「{text}」')
        ctrl = find_control(reader, text)
        how = uia_activate(ctrl)
        if how:
            log(f'     UIA {how} 成功')
            time.sleep(0.25)
            return True
        log(f'  ✗ UIA 也激活不了「{text}」，跳过')
        return False

    clicker.click(x, y)
    return True


def submit_quiz(reader, clicker, log=print, should_stop=None, confirm_wait=1.5):
    """
    点「提交」，再在二次确认弹窗里点「确定」。

    提交是不可逆的，调用方必须先把"用户确实要提交"这件事确认好
    （config 里的 auto_submit，或者界面上的确认框）。
    """
    stop = should_stop or (lambda: False)

    items = reader.read()
    if stop() or has_captcha(items):
        log('  ⏹ 已停止或出现验证码，没有提交')
        return False
    btn = find_submit_button(items)
    if not btn:
        log('  ✗ 页面上找不到「提交/交卷」按钮，没有提交')
        return False

    log(f'  → 点「{btn["text"].strip()}」 ({btn["cx"]},{btn["cy"]})')
    if not click_item(reader, clicker, btn, log):
        return False

    if not sleep_interruptible(confirm_wait, stop):
        log('  ⏹ 提交过程中被停止')
        return False

    # 二次确认弹窗
    items2 = reader.read()
    if stop() or has_captcha(items2):
        log('  ⏹ 已停止或出现验证码，不再确认提交')
        return False
    confirms = [
        it for it in items2
        if CONFIRM_BTN_RE.match(it['text'].strip())
        and it['w'] > 20
        and not (abs(it['cx'] - btn['cx']) < 8 and abs(it['cy'] - btn['cy']) < 8)
    ]
    if not confirms:
        log('  ⚠ 没看到二次确认弹窗（可能已经直接提交了，或者弹窗结构不认）')
        return True

    confirms.sort(key=lambda it: it['y'])
    c = confirms[-1]          # 弹窗一般在最上层、更靠下
    log(f'  → 弹窗点「{c["text"].strip()}」 ({c["cx"]},{c["cy"]})')
    return bool(click_item(reader, clicker, c, log))


# ══════════════════════════════════════════════════════════════════
#  知识点掌握度模式
#
#  页面结构（实测，国家安全教育 · 114 个知识点）：
#
#    heading "政治安全"                     ← 章节
#    list
#      listitem > button "政治安全的内涵"    ← 方框（一个知识点）
#      listitem > button "政治安全的重要性"
#    ...
#
#  点一个方框 → 悬浮框 "XX 掌握度：NN% 提升掌握度"
#  点「提升掌握度」→ 跳到 /exam?name=..&knowledgeId=..&idStr=..
#  → 一张独立小测（5 题，答题卡 1..5，上一题/下一题/提交）
#  → 提交 → 这页**没有返回按钮**，只能浏览器后退回到方框列表 → 下一个
# ══════════════════════════════════════════════════════════════════

# 方框名单里绝不该出现的词（图例、统计、标题）
KP_BLOCKLIST = re.compile(
    r'知识点总数|平均掌握度|掌握度热力图|薄弱点|遗漏点|免考|掌握较好|掌握一般'
    r'|基本信息|AI助教|本课程知识点|已作答|未作答|答题卡|客观题'
)


def looks_like_kp_name(text):
    """这行字像不像一个知识点名，而不是图例/统计数字/课件文件名。"""
    t = (text or '').strip()
    if not (3 <= len(t) <= 40):
        return False
    if KP_BLOCKLIST.search(t):
        return False
    if re.fullmatch(r'[\d\s%.]+', t):
        return False
    # 课件列表也挂在 list 上（实测冒出过「政治安全260721.pptx」），
    # 按扩展名挡掉，别把它当知识点去点
    if re.search(r'\.(pptx?|docx?|pdf|xlsx?|mp4|zip|rar)$', t, re.I):
        return False
    cjk = sum(1 for ch in t if '\u4e00' <= ch <= '\u9fff')
    return cjk >= 2


def read_mastery_grid(reader, log=print):
    """
    读出所有知识点方框（按页面顺序，带章节）。

    走 ListControl → ListItemControl 的层级，不靠扁平文本猜：
    扁平读法会把「掌握较好 100-80(含)」「遗漏点 0」这些图例、
    以及章节名一起当成方框，点下去就是点空白。

    两个坑（都实测踩过）：
      · 课件列表也挂在 list 上，会冒出「政治安全260721.pptx」→ 按扩展名 + 尺寸挡
      · **同一个知识点在页面上出现两次**：网格里的方框(126x126)，
        和下面 AI 助教总结里的卡片(211x157)。去重时必须留方框那份，
        否则拿到的是卡片坐标，点不到、也读不到色。
    """
    raw = []
    for lst in reader.read_lists():
        chapter = (lst.get('chapter') or '').strip()
        for it in lst.get('items') or []:
            if not looks_like_kp_name(it['name']):
                continue
            # 方框大致是正方形；课件条目是长条形
            if not (70 <= it['w'] <= 240 and 70 <= it['h'] <= 240):
                continue
            rec = dict(it)
            # click_item 认的是 'text'，read_lists 给的是 'name'
            rec['text'] = it['name']
            rec['chapter'] = chapter
            raw.append(rec)

    if not raw:
        return []

    # 用众数尺寸当"方框尺寸"，只保留这一种 —— 卡片和方框的高度差得很明显
    sizes = {}
    for r in raw:
        key = (round(r['w'] / 10.0) * 10, round(r['h'] / 10.0) * 10)
        sizes[key] = sizes.get(key, 0) + 1
    tw, th = max(sizes, key=lambda k: sizes[k])
    keep = [r for r in raw if abs(r['w'] - tw) <= 12 and abs(r['h'] - th) <= 12]

    tiles, seen = [], set()
    for r in keep:
        if r['name'] in seen:
            continue
        seen.add(r['name'])
        r['index'] = len(tiles)
        tiles.append(r)
    return tiles


# ── 方框颜色 = 掌握度分档 ────────────────────────────────────────
#
# 实测色值（从实际页面的截图量的）：
#   绿    #8CE5A2  (140,229,162)   掌握较好 100-80     ≈ 全对
#   橙    #FFCB66  (255,203,102)   掌握一般  80-60
#   粉红  #FFA2A2  (255,162,162)   薄弱点    60-0
#   灰/白 ~ 底色，饱和度极低        遗漏点    0（没做过）
#   免考  另一个颜色，暂归 'other'
#
# 判据用**色相**而不是绝对 RGB：换主题、换显示器色温、开夜间模式都还能分对。
# UIA 只给矩形不给颜色，所以只能读像素。
#
# 采样点避开中心 —— 方框是 126x126，中心正好是两行标题，
# 只读中心会把绿方框读成白色（或者干脆读到黑字）。
TILE_FILL_POINTS = (
    (0.10, 0.10), (0.90, 0.10),
    (0.10, 0.90), (0.90, 0.90),
    (0.08, 0.50),
)

# 越靠前越优先：先把最差的补上
BAND_RANK = {'red': 0, 'amber': 1, 'grey': 2, 'other': 3, 'green': 9}
BAND_LABEL = {'green': '绿·全对', 'amber': '橙·一般', 'red': '粉·薄弱',
              'grey': '灰·未做', 'other': '其他'}


def rgb_hue_sat(rgb):
    """返回 (色相 0-360, 饱和度 0-1)。灰/白时饱和度接近 0，色相无意义。"""
    r, g, b = [c / 255.0 for c in rgb]
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d < 1e-6:
        return 0.0, 0.0
    if mx == r:
        h = 60.0 * (((g - b) / d) % 6)
    elif mx == g:
        h = 60.0 * ((b - r) / d + 2)
    else:
        h = 60.0 * ((r - g) / d + 4)
    return h, d


def classify_rgb(rgb):
    """
    一个像素属于哪一档。

    (255,203,102) → 色相 39.6 → amber
    (255,162,162) → 色相 0.0  → red
    (140,229,162) → 色相134.8 → green
    灰/白        → 饱和度 < 0.06 → grey
    """
    h, sat = rgb_hue_sat(rgb)
    if sat < 0.06:
        return 'grey'
    if 85 <= h <= 175:
        return 'green'
    if 25 <= h < 85:
        return 'amber'
    if h < 25 or h >= 330:
        return 'red'
    return 'other'


def grab_screen():
    """
    截一张全屏图，之后所有取色都从这张图上读。

    为什么不用 pyautogui.pixel()：64 位下它走 gdi32.GetPixel，
    DC 句柄一变大就炸 `OverflowError: int too long to convert`。
    实测同一份坐标，有的点出 (30,27,38)，有的点直接抛异常 —— 完全不可靠。
    screenshot() 走的是另一条路，一直正常；而且一次截图取 500 多个点，
    比调 500 次 GDI 更快。
    """
    try:
        return pyautogui.screenshot()
    except Exception:
        return None


def tile_band(tile, img=None):
    """
    方框属于哪一档。取 5 个填充色采样点的众数。

    众数而不是最大值/平均：底色是整块纯色，众数最稳；
    边上偶尔压到阴影、选中框，会被投成少数派直接忽略。
    """
    if img is None:
        img = grab_screen()
    votes = {}
    for fx, fy in TILE_FILL_POINTS:
        px = int(tile['x'] + tile['w'] * fx)
        py = int(tile['y'] + tile['h'] * fy)
        if img is not None:
            try:
                if not (0 <= px < img.width and 0 <= py < img.height):
                    continue
                rgb = img.getpixel((px, py))
            except Exception:
                continue
        else:
            try:
                rgb = pyautogui.pixel(px, py)
            except Exception:
                continue
        band = classify_rgb((int(rgb[0]), int(rgb[1]), int(rgb[2])))
        votes[band] = votes.get(band, 0) + 1
    if not votes:
        return None
    return max(votes, key=lambda k: votes[k])


def tile_is_done(tile, cfg=None):
    """绿色 = 全对。判不准就返回 False —— 宁可真去重做一次。"""
    return tile_band(tile) == 'green'


# 悬浮框里的精确得分。实测文本形如
# 「总体国家安全观的丰富内涵 掌握度：100% 提升掌握度」
MASTERY_PCT_RE = re.compile(r'掌握度\s*[:：]?\s*(\d{1,3})\s*%')


def hover_tile(tile):
    """
    把鼠标移到方框上，触发悬浮框。

    先把指针挪开再移上来：tooltip 是 mouseenter 触发的，
    指针本来就停在那个方框上时不会再触发一次。
    """
    try:
        pyautogui.moveTo(tile['cx'], max(0, tile['cy'] - 200), duration=0.10)
        time.sleep(0.10)
        pyautogui.moveTo(tile['cx'], tile['cy'], duration=0.15)
        return True
    except Exception:
        return False


def read_mastery_pct(reader, tile, settle=0.45):
    """
    读这个方框**精确**的掌握度百分比。

    **颜色只能分档**：绿色 = 掌握较好 = 80~100 共用一个颜色，
    所以 80% 和 100% 在颜色上是一模一样的。
    要判断"是不是全对"，只能读悬浮框里的数字。

    返回 int 或 None（读不到就返回 None，调用方自己决定怎么兜）。
    """
    if not hover_tile(tile):
        return None
    if not sleep_interruptible(settle):
        return None

    items = reader.read()
    if not items:
        items = reader.read_window()

    best = None
    for it in items:
        m = MASTERY_PCT_RE.search(it['text'] or '')
        if not m:
            continue
        try:
            pct = int(m.group(1))
        except Exception:
            continue
        if not (0 <= pct <= 100):
            continue
        # 离方框越近越可信。页面左下角还有个「当前知识点掌握度」面板，
        # 不判距离会把它的数字读成方框的。
        dist = abs(it['cy'] - tile['cy']) + abs(it['cx'] - tile['cx']) // 2
        if best is None or dist < best[0]:
            best = (dist, pct)

    if best is None or best[0] > 500:
        return None
    return best[1]


def probe_colors(cfg, log=print):
    """校准用：把每个方框的色值/分档打出来。"""
    reader = ScreenReader(cfg['browser_keyword'])
    if not reader.connect():
        log('❌ 连不上浏览器页面')
        return
    tiles = read_mastery_grid(reader, log=log)
    if not tiles:
        log('❌ 没识别到方框（方框那页得是当前激活标签页）')
        return

    log(f'方框 {len(tiles)} 个，逐个采样（色相/饱和度/分档）：')
    if not reader.bring_to_front():
        log('❌ 拉不到前台 —— 浏览器被别的窗口盖着（游戏 / 全屏视频 / 别的应用）')
        log('   先手动切到浏览器再跑；现在读到的屏幕不是网页')
        return
    time.sleep(0.4)
    park_mouse()          # 鼠标停在方框上会弹出 tooltip，盖住邻居的颜色
    count = {}
    img = grab_screen()
    for t in tiles:
        if not is_visible(t):
            log(f'  视口外    {t["name"][:24]}')
            continue
        bands = []
        raw = []
        for fx, fy in TILE_FILL_POINTS:
            px = int(t['x'] + t['w'] * fx)
            py = int(t['y'] + t['h'] * fy)
            if img is None or not (0 <= px < img.width and 0 <= py < img.height):
                continue
            try:
                rgb = img.getpixel((px, py))
            except Exception:
                continue
            rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
            h, s = rgb_hue_sat(rgb)
            raw.append(f'#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X} h{h:3.0f} s{s:.2f}')
            bands.append(classify_rgb(rgb))
        band = max(set(bands), key=bands.count) if bands else '?'
        count[band] = count.get(band, 0) + 1
        extra = ''
        if band == 'green':
            # 绿色只是「掌握较好」这一档（80~100），必须再读百分比才知道满没满
            pct = read_mastery_pct(reader, t)
            extra = f'  → {pct}%' if pct is not None else '  → 读不到%'
            if pct is not None and pct >= 100:
                count['full'] = count.get('full', 0) + 1
        log(f'  {BAND_LABEL.get(band, band):<8s} {t["name"][:24]:<26s} '
            f'{raw[0] if raw else "":<22s}{extra}')
        park_mouse()

    log('\n分档统计: ' + ' · '.join(f'{BAND_LABEL.get(k, k)} {v}'
                                   for k, v in sorted(count.items(),
                                                      key=lambda kv: BAND_RANK.get(kv[0], 9))))
    full = count.pop('full', 0)
    if count.get('green'):
        log(f'绿色 {count["green"]} 个里，满分(100%) {full} 个；'
            f'其余 {count["green"] - full} 个是 80~99%，会被重做')
    log(f'判定：满分跳过，其余全部重做；分数线 mastery.target_pct = '
        f'{((cfg.get("mastery") or {}).get("target_pct", 100))}')


def mastery_state_path(cfg):
    m = cfg.get('mastery') or {}
    name = m.get('state_file') or 'mastery_state.json'
    if os.path.isabs(name):
        return name
    return os.path.join(app_dir(), name)


def load_mastery_state(cfg):
    """上次跑到哪了。坏了就当空的，不影响开跑。"""
    p = mastery_state_path(cfg)
    try:
        with open(p, 'r', encoding='utf-8') as f:
            st = json.load(f)
        if not isinstance(st, dict):
            raise ValueError('not a dict')
        st.setdefault('done', [])
        st.setdefault('failed', [])
        return st
    except Exception:
        return {'done': [], 'failed': [], 'updated': ''}


def save_mastery_state(cfg, st):
    p = mastery_state_path(cfg)
    st['updated'] = time.strftime('%Y-%m-%d %H:%M:%S')
    try:
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(st, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def answer_page(reader, clicker, solver, cfg, qs, should_stop=None, log=print,
                index=None, total=None):
    """
    答完当前这一屏的所有题。返回 (作答数, 是否被停止)。

    常规考试和知识点掌握度两个模式共用这一份 —— 之前这段代码
    只写在 run_loop 里，加新模式就得复制一遍，迟早两边不一致。

    index / total：长页面模式一次只传一道题进来，用它们把日志编号
    显示成"第 3/16 题"而不是每道都是 [1]。
    """
    stop = should_stop or (lambda: False)
    answered, stopped = 0, False

    for i, q in enumerate(qs, 1):
        if stop():
            log('⏹ 已停止')
            stopped = True
            break

        # 日志里的编号：单屏模式用本轮序号，长页面模式用"第几/共几"
        if index is not None:
            label = f'{index}/{total}' if total else str(index)
        else:
            label = str(i)

        if getattr(solver, 'quota_exhausted', False):
            log('⛔ 额度用完，不再往下问了')
            stopped = True
            break

        ans, how = solver.solve(q)
        if not ans:
            log(f'  [{label}] ✗ 未命中 | {q["stem"][:44]}')
            continue
        tg = targets_for(q, ans)
        if not tg:
            # 映射失败最容易被忽略：AI 给了答案、日志里也有，但这题其实没点。
            # 把题干和选项一起打出来，才能看出是答案形式不对还是识别歪了。
            solver.stats['unmap'] = solver.stats.get('unmap', 0) + 1
            log(f'  [{label}] ✗ 答案 {ans} 无法映射到选项 | 题干: {q["stem"][:56]}'
                f' | 选项: {"".join(o["letter"] for o in q["options"])}')
            continue

        letters = ''.join(t['letter'] for t in tg)
        log(f'  [{label}] {q["type"]:<7s} → {letters} ({how}) | {q["stem"][:40]}')

        if cfg['dry_run']:
            for t in tg:
                log(f'        将点 ({t["cx"]},{t["cy"]}) {t["letter"]}. {t["label"][:30]}')
        else:
            offset = cfg.get('click_offset_x', 0)
            live = None
            if cfg.get('verify_before_click', True):
                # 复核：页面在这几秒里变过没有？按题干重新定位，不认旧坐标
                live = locate_options_now(reader, q)
                if not live:
                    log('  ⚠ 复核时找不到这道题了（页面变了？），这题跳过不点')
                    continue
                if any(t['letter'] not in live for t in tg):
                    log('  ⚠ 复核时部分选项不存在，整题跳过')
                    continue
            all_clicked = True
            for t in tg:
                if stop():
                    stopped = True
                    break
                cx, cy = t['cx'], t['cy']
                if live is not None:
                    hit = live.get(t['letter'])
                    if not hit:
                        log(f'  ⚠ 复核时页面里没有选项 {t["letter"]}，跳过')
                        continue
                    if abs(hit[0] - cx) > 1 or abs(hit[1] - cy) > 1:
                        log(f'     ↻ 坐标已变 ({cx},{cy}) → ({hit[0]},{hit[1]})，按新的点')
                    cx, cy = hit

                # 坐标落在屏幕外/任务栏死区 → **先把这道题滚进视口再点**。
                # 以前直接退回 UIA 激活：能用，但慢且不稳（实测 cy=5490
                # 那种深在页面下方的题，UIA 兜底经常点不动，整题就白丢）。
                if in_dead_zone(cy) or not on_screen(cx + offset, cy):
                    why = '屏幕外' if not on_screen(cx + offset, cy) else '任务栏死区'
                    log(f'     · 选项 {t["letter"]} 的 ({cx + offset},{cy}) 在{why}，先滚进来')
                    scrolled = scroll_question_into_view(reader, q)
                    if scrolled:
                        # 滚动之后坐标变了，重新取一次
                        fresh = locate_options_now(reader, q) or {}
                        hit2 = fresh.get(t['letter'])
                        if hit2:
                            cx, cy = hit2
                            log(f'       ↻ 滚动后坐标 ({hit2[0]},{hit2[1]})')
                    if in_dead_zone(cy) or not on_screen(cx + offset, cy):
                        log(f'     · 还是点不到，退回 UIA 激活')

                target = {'text': t['label'], 'cx': cx + offset, 'cy': cy}
                if not click_item(reader, clicker, target, log):
                    log(f'  ⚠ 选项 {t["letter"]}（{t["label"][:14]}）没点上')
                    all_clicked = False
                    break
                if not sleep_interruptible(cfg['interval_ms'] / 1000.0, stop):
                    stopped = True
                    break
            if stopped:
                break
            if not all_clicked:
                continue
        answered += 1
        # 记下"这个答案对应哪些选项内容"。智慧树的选项顺序是随机排列的，
        # 下次同一个字母可能指向别的内容 —— 有指纹才能发现并改用 AI。
        try:
            remember = getattr(solver, 'remember_fingerprint', None)
            if callable(remember) and remember(q, ans):
                save = getattr(solver, 'save_bank', None)
                if callable(save):
                    save()
        except Exception:
            pass

    return answered, stopped


def _hover_tile(clicker, tile):
    """
    把鼠标移到方框上，触发 tooltip。

    关键：先把鼠标挪到别处再移上去。element-ui 的提示是 mouseenter 触发的，
    鼠标本来就停在那个方框上时不会再触发一次 —— 从列表页回来的时候
    指针正好还留在上一个方框的位置，直接 hover 是没反应的。
    """
    try:
        pyautogui.moveTo(tile['cx'], max(0, tile['cy'] - 220), duration=0.10)
        time.sleep(0.12)
    except Exception:
        pass
    clicker.hover(tile['cx'], tile['cy'])


def locate_tile_now(reader, name):
    """
    按名字重新读一次方框，拿它**当前**的坐标。

    从列表页退回来时页面会重排/滚动，启动时读的那批坐标就过期了 ——
    实测第 4 个方框就是这么悬浮不到、三次都没出「提升掌握度」的
    （前面三个用的还是同一批旧坐标，运气好没被挪动）。
    """
    want = (name or '').strip()
    if not want:
        return None
    try:
        lists = reader.read_lists()
    except Exception:
        return None
    for lst in lists:
        for it in lst.get('items') or []:
            nm = (it.get('name') or '').strip()
            if nm == want or nm.startswith(want) or want.startswith(nm):
                rec = dict(it)
                rec['text'] = it['name']
                return rec
    return None


def open_mastery_tile(reader, clicker, tile, cfg, should_stop=None, log=print):
    """
    点开一个知识点方框：悬浮出「提升掌握度」→ 点它 → 进入小测页。

    只悬浮，不点方框。点方框在有些渲染下会打开"知识点详情"侧栏，
    把网格盖住 —— 之后再怎么悬浮都碰不到方框，看起来像"按钮不出现"。
    """
    m = cfg.get('mastery') or {}
    stop = should_stop or (lambda: False)

    def _read_all():
        """先读当前 Document，再兜底读整窗（悬浮层有时挂在 Document 外面）。"""
        items = []
        try:
            items.extend(reader.read() or [])
        except Exception:
            pass
        try:
            items.extend(reader.read_window() or [])
        except Exception:
            pass
        return items

    def _near(items, tile, limit=520):
        """按离方框中心的距离排序 —— 页面上别处也可能有「去练习」按钮。"""
        def d(it):
            return abs(it['cx'] - tile['cx']) + abs(it['cy'] - tile['cy'])
        cands = [it for it in items if d(it) <= limit]
        cands.sort(key=d)
        return cands

    def _find_open_btn(tile):
        items = _read_all()
        near = _near(items, tile)
        # 1) 精确文案，取最近的那个
        for it in near:
            if OPEN_TILE_BTN_RE.match(it['text'].strip()) and it['w'] > 10:
                return it
        # 2) 文案变了：走统一判断（短 + 带关键词 + 不是图例），同样取最近的
        for it in near:
            if looks_like_open_btn(it['text'], it['w']):
                log(f'    · 按模糊匹配认到按钮「{it["text"].strip()}」')
                return it
        return None

    def _dump_nearby(tile):
        """失败了就把方框附近到底有什么打出来，省得靠猜。"""
        try:
            items = _read_all()
            near = _near(items, tile, limit=420)
            shown = [f'「{it["text"].strip()[:14]}」' for it in near
                     if it['text'].strip()][:10]
            if shown:
                log('      方框附近实际有：' + ' '.join(shown))
            else:
                log('      方框附近一个可见文字都没有（悬浮可能没生效）')
        except Exception:
            pass

    btn = None
    for attempt in range(4):
        if attempt:
            log(f'    · 还没出开方框的按钮，重试第 {attempt} 次')
            # 以前这里盲按 Esc，想关掉误开的详情浮层。但页面自己可能把 Esc
            # 绑成了「返回上一页」—— 实测会把脚本带回上一个界面，看起来
            # 就是"它自己返回了"。改成先判断还在不在方框列表：
            #   · 还在列表 → 什么都不用做，重悬一次就行
            #   · 不在列表 → 正规地退回来（点返回按钮 / Alt+←）
            if not looks_like_mastery(reader.read()):
                log('      · 已经不在方框列表了，先正常退回来')
                if not exit_mastery_exam(reader, clicker, cfg, stop, log):
                    return False
            time.sleep(0.3)
            fresh = locate_tile_now(reader, tile['name'])
            if fresh:
                if abs(fresh['cx'] - tile['cx']) > 2 or abs(fresh['cy'] - tile['cy']) > 2:
                    log(f'      ↻ 方框坐标变了 ({tile["cx"]},{tile["cy"]}) → '
                        f'({fresh["cx"]},{fresh["cy"]})，按新的来')
                tile = fresh

        _hover_tile(clicker, tile)
        if not sleep_interruptible(0.7, stop):
            return False
        btn = _find_open_btn(tile)
        if btn:
            break

    if not btn:
        log('    ✗ 找不到打开方框的按钮（提升掌握度/去练习 之类）')
        _dump_nearby(tile)
        return False

    log(f'    → 点「{btn["text"].strip()}」 ({btn["cx"]},{btn["cy"]})')
    if not click_item(reader, clicker, btn, log):
        return False
    if not sleep_interruptible(m.get('wait_open', 2.2), stop):
        return False

    # 校验真的进了小测页。tooltip 有时候会把第一次点击吞掉（它自己先消失），
    # 不校验的话下一步就会对着方框列表当小测页答，然后一路错下去。
    if _in_quiz(reader):
        return True

    log('    · 点了没进小测页，重新悬浮再点一次')
    fresh = locate_tile_now(reader, tile['name']) or tile
    _hover_tile(clicker, fresh)
    if not sleep_interruptible(0.6, stop):
        return False
    btn2 = _find_open_btn(fresh) or btn
    if not click_item(reader, clicker, btn2, log):
        return False
    if not sleep_interruptible(m.get('wait_open', 2.2), stop):
        return False
    if _in_quiz(reader):
        return True

    log('    ✗ 两次都没进小测页 —— 这个方框先跳过')
    return False


def _in_quiz(reader):
    """当前这页是不是那个知识点小测。"""
    items = reader.read()
    return bool(looks_like_mastery_exam(items) or looks_like_exam(items))


def solve_mastery_exam(reader, clicker, solver, cfg, should_stop=None, log=print):
    """
    把当前这个知识点的小测答完并提交。

    返回 (status, 作答数)，status 取值：
      submitted   已提交
      stopped     被叫停
      captcha     碰到验证码
      no_questions 没识别到题目 / 页不对
      no_submit   提交没走完
    """
    m = cfg.get('mastery') or {}
    stop = should_stop or (lambda: False)
    total, pages = 0, 0
    last_sig, same = None, 0
    max_pages = int(m.get('max_pages', 40) or 40)

    while pages < max_pages:
        if stop():
            return 'stopped', total
        pages += 1

        items = reader.read()
        if has_captcha(items):
            log('    ⚠ 出现验证码 —— 停手，交给你点')
            return 'captcha', total
        if not (looks_like_mastery_exam(items) or looks_like_exam(items)):
            log('    ⚠ 这页不像小测页了（被踢出去 / 加载失败）')
            return 'no_questions', total

        qs = group_questions(items)
        if not qs:
            if pages == 1:
                log('    ✗ 本屏没有识别到题目')
                return 'no_questions', total
            break

        # 翻页没生效 = 到最后一屏了（和常规考试同一个判据）
        sig = tuple(q['key'][:80] for q in qs)
        if sig == last_sig:
            same += 1
            if same >= 1:
                log('    · 翻页后题目没变 → 到最后一屏')
                break
        else:
            same, last_sig = 0, sig

        log(f'    ── 第 {pages} 屏：{len(qs)} 题 ──')
        n, stopped = answer_page(reader, clicker, solver, cfg, qs, stop, log)
        total += n
        if stopped:
            return 'stopped', total

        nxt = find_next_button(items)
        if not nxt:
            break
        log(f'    → 点「下一题」({nxt["cx"]},{nxt["cy"]})')
        if not click_item(reader, clicker, nxt, log):
            break
        if not sleep_interruptible(m.get('wait_page', 1.6), stop):
            return 'stopped', total

    if stop():
        return 'stopped', total

    if not m.get('auto_submit', True):
        log('    · mastery.auto_submit 关着，不提交（这次白跑）')
        return 'no_submit', total

    if has_captcha(reader.read()):
        log('    ⚠ 提交前看到验证码 —— 停手')
        return 'captcha', total

    log('    → 提交')
    if not submit_quiz(reader, clicker, log=log, should_stop=stop):
        return 'no_submit', total
    sleep_interruptible(m.get('wait_back', 2.5), stop)

    # 提交后那一页可能是"得分明细 / 答案解析"，里面也许直接写着正确答案。
    # 抓下来存一份 —— 有这个就能把重做从"再猜一次"变成"照着抄"。
    if m.get('dump_result', True) and _DUMP_COUNT['n'] < int(m.get('dump_limit', 5) or 5):
        if dump_page_text(reader, '提交后结果页', os.path.join(app_dir(), 'result_page.txt')):
            _DUMP_COUNT['n'] += 1
            log(f'    📄 结果页已存到 result_page.txt（第 {_DUMP_COUNT["n"]} 次）')

    # 顺手把这一页上的「正确答案」抄进题库 —— 下次同题直接命中，
    # 不用再花钱问 AI，也不会重蹈上次的错误。
    if m.get('grab_answers', True) and solver is not None:
        collect_answers_from_page(reader, solver, cfg, log=log)

    return 'submitted', total


def exit_mastery_exam(reader, clicker, cfg, should_stop=None, log=print):
    """
    从小测页退回方框列表。

    实测这页 UIA 树里只有 上一题 / 下一题 / 提交，**没有返回也没有退出**，
    所以主路径是浏览器后退 Alt+←；页面上要是冒出返回类按钮就先点它（更稳）。
    """
    m = cfg.get('mastery') or {}
    stop = should_stop or (lambda: False)
    wait = float(m.get('wait_back', 2.5) or 2.5)

    if looks_like_mastery(reader.read()):
        return True

    # 提交之后不一定直接回到列表：实测有一次是先进了结果页，
    # 后退一次只回到小测页，再退一次才到方框列表。
    # 所以这里最多退 4 次，每一步都先试按钮、再试 Alt+←。
    max_back = 4
    for attempt in range(max_back):
        if stop():
            return False

        # a) 页面上有 返回/关闭/完成/我知道了 就点它（比后退稳）
        cands = [it for it in reader.read()
                 if EXIT_BTN_RE.match(it['text'].strip()) and it['w'] > 18]
        if cands:
            cands.sort(key=lambda it: (not it.get('enabled', True), it['y']))
            b = cands[0]
            log(f'    ← 点「{b["text"].strip()}」 ({b["cx"]},{b["cy"]})')
            click_item(reader, clicker, b, log)
            if sleep_interruptible(wait, stop) and looks_like_mastery(reader.read()):
                return True
            continue

        # b) 浏览器后退
        log(f'    ← 没有可点的返回按钮，用 Alt+← 后退（第 {attempt + 1} 次）')
        try:
            reader.activate()
            time.sleep(0.2)
        except Exception:
            pass
        try:
            pyautogui.hotkey('alt', 'left')
        except Exception as e:
            log(f'    ✗ 发不出 Alt+←: {e}')
            return False

        if not sleep_interruptible(wait, stop):
            return False
        for _ in range(5):
            if looks_like_mastery(reader.read()):
                return True
            if not sleep_interruptible(0.5, stop):
                return False

    # 退不回去。把当前页面前几个文本打出来 —— 否则"退不回去"根本没法查。
    log('    ✗ 后退 %d 次都没回到方框列表，当前页面是：' % max_back)
    for it in reader.read()[:10]:
        if it['text'].strip():
            log(f'        ({it["x"]:5d},{it["y"]:5d}) {it["text"][:52]}')
    return False


def _scan_bands(tiles):
    """给一批方框打分档，返回 {名字: band}。整批共用一张截图。"""
    img = grab_screen()
    out = {}
    for t in tiles:
        try:
            out[t['name']] = tile_band(t, img)
        except Exception:
            out[t['name']] = None
    return out


def park_mouse():
    """
    把鼠标挪到页面左边的空白处。

    读颜色之前必须做：鼠标停在方框上时 tooltip 是展开的，
    它会盖住旁边的方框 —— 实测把一块灰方框读成了 #09090B（黑）。
    """
    try:
        w, h = screen_size()
        pyautogui.moveTo(12, int(h * 0.45), duration=0.12)
        time.sleep(0.30)
    except Exception:
        pass


def is_visible(tile):
    """这个方框现在真的在屏幕上吗（滚出去的就点不到、也读不准色）。"""
    x, y = tile['cx'], tile['cy']
    if not on_screen(x, y):
        return False
    if in_dead_zone(y):
        return False
    return True


# ══════════════════════════════════════════════════════════════════
#  紧急停止：光标在左上角"停留"才算
# ══════════════════════════════════════════════════════════════════
CORNER_PX = 3         # 距左上角多少像素内算"在角上"
CORNER_HOLD = 0.6     # 连续停留多久算"真的要停"
CORNER_SAMPLE = 0.15  # 采样间隔


def cursor_pos():
    try:
        x, y = pyautogui.position()
        return int(x), int(y)
    except Exception:
        return None


def at_corner(pos=None):
    p = pos if pos is not None else cursor_pos()
    if not p:
        return False
    return p[0] <= CORNER_PX and p[1] <= CORNER_PX


def start_corner_guard(stop_event, log=None):
    """
    光标在左上角连续停留 CORNER_HOLD 秒 → 停机。

    为什么不用 pyautogui 的 FAILSAFE：它只看"这一瞬间光标在不在 (0,0)"。
    换过分辨率/多屏/高 DPI 的机器上，我们自己的 SetCursorPos 会被系统
    夹到 (0,0)，紧接着下一句 pyautogui 调用就抛 FailSafeException ——
    用户一根手指都没碰鼠标，却"触发了紧急停止"。

    现在只认"停留 + 位置不变"：路过一两帧不算，要按住不放才算，
    而且会把当时的光标坐标写进日志，方便判断是谁动的。
    """
    def loop():
        since = None
        last = None
        while True:
            time.sleep(CORNER_SAMPLE)
            try:
                if stop_event.is_set():
                    return
            except Exception:
                return
            p = cursor_pos()
            if p is None:
                continue
            if at_corner(p):
                if since is None:
                    since = time.time()
                    last = p
                elif time.time() - since >= CORNER_HOLD and p == last:
                    try:
                        stop_event.set()
                    except Exception:
                        pass
                    if log:
                        log(f'⏹ 鼠标停在左上角 {CORNER_HOLD:.1f} 秒，已停止'
                            f'（光标 {p[0]},{p[1]}）')
                    return
                else:
                    last = p
            else:
                since = None
                last = None

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def wheel(notches, x, y):
    """
    在 (x,y) 处发滚轮事件。负数 = 向下滚。

    **不能用 pyautogui.scroll**：这个环境里它是哑的 —— 实测
    wheel 之后页面纹丝不动（y 只差 4px 的布局抖动），
    PageDown / Ctrl+End 也一样。而 Win32 的 mouse_event 一次 -720 就翻了整整一屏。
    和 pyautogui.pixel 那个 GetPixel 崩掉是同一类毛病：别信它的输入注入。
    """
    try:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
    except Exception:
        return False
    time.sleep(0.10)
    delta = int(notches) * 120          # 一格 = 120
    try:
        ctypes.windll.user32.mouse_event(0x0800, 0, 0, delta, 0)   # MOUSEEVENTF_WHEEL
        return True
    except Exception:
        return False


def scroll_page(notches=6, down=True, at=None):
    """
    滚一屏。

    at: 把鼠标放哪儿再滚。默认放屏幕中间 —— 但如果浏览器窗口不是全屏，
    屏幕中间可能落在别的窗口上，滚的就是别人。所以调用方应该传一个
    确实在网格上的点。
    """
    if at is None:
        w, h = screen_size()
        at = (w // 2, int(h * 0.55))
    wheel(-abs(notches) if down else abs(notches), at[0], at[1])
    time.sleep(0.55)


def scroll_page_top(reader=None, rounds=4, notches=15):
    """
    滚回页面顶部。

    不用 Ctrl+Home —— 实测键盘注入在这个页面上也不生效。
    直接往上狂滚几轮，每轮都重读一次确认可见方框换了没有。
    """
    w, h = screen_size()
    at = (w // 2, int(h * 0.55))
    if reader is not None:
        tiles = read_mastery_grid(reader)
        anchor = grid_anchor(tiles)
        if anchor:
            at = anchor

    prev = None
    for _ in range(max(1, rounds)):
        wheel(abs(notches), at[0], at[1])
        time.sleep(0.5)
        if reader is None:
            continue
        tiles = read_mastery_grid(reader)
        vis = visible_names(tiles)
        if prev is not None and vis == prev:
            return                     # 滚不动了 = 已经在顶上
        prev = vis
        anchor = grid_anchor(tiles)
        if anchor:
            at = anchor


def grid_anchor(tiles):
    """从一个方框列表里挑一个"确实在网格上"的坐标，用来当滚轮落点。"""
    vis = [t for t in tiles if is_visible(t)]
    if not vis:
        return None
    vis.sort(key=lambda t: (t['cy'], t['cx']))
    return vis[len(vis) // 2]['cx'], vis[len(vis) // 2]['cy']


def visible_names(tiles):
    """当前视口里能看到的方框名字（用来判断"滚动了没有"）。"""
    return tuple(t['name'] for t in tiles if is_visible(t))


def sort_tiles_visual(tiles):
    """
    按**人眼看到的顺序**排：先上下（一行一行），再左右。

    不能直接用 DOM 顺序，也不能按颜色排 —— 之前按"最差优先"排序输出，
    干跑列表看起来完全是乱的，和页面上的网格对不上。
    """
    return sorted(tiles, key=lambda t: (round(t['cy'] / 40.0), t['cx']))


def scroll_until_changed(reader, tiles, down=True, max_tries=4, notches=5):
    """
    往下滚，直到**可见方框真的换了**为止。

    为什么不能滚一下就完事：
      · 滚轮可能落在不可滚的区域上，什么都没动
      · 页面可能有多个滚动容器
      · 一屏的高度和 5 格滚轮不一定对得上
    所以每滚一次就重读一遍，比对可见方框名字；没变就换个滚法再试。
    返回 (新的方框列表, 可见名字, 滚了几次)。滚不动会返回原样。
    """
    before = visible_names(tiles)
    cur = tiles

    for attempt in range(max_tries):
        # 锚点每次重新算。页面滚下去之后，原来那个坐标可能已经落在侧栏、
        # 吸顶表头或空白上 —— 滚轮在那儿是哑的，看起来就像"滚不动"。
        scroll_page(notches, down=down, at=grid_anchor(cur))
        park_mouse()
        fresh = read_mastery_grid(reader)
        if fresh:
            cur = fresh
        after = visible_names(cur)
        if after and after != before:
            return cur, after, attempt + 1

        # 滚轮没反应：连发两倍再试，锚点用最新的
        scroll_page(notches * 2, down=down, at=grid_anchor(cur))
        park_mouse()
        fresh = read_mastery_grid(reader)
        if fresh:
            cur = fresh
        after = visible_names(cur)
        if after and after != before:
            return cur, after, attempt + 1

    return cur, visible_names(cur), max_tries


def calibrate_wheel(reader):
    """
    量一下"滚一格大约移动多少像素"，给 scroll_to_tile 用。

    页面高度不知道、缩放不知道，硬编码格数一定会滚过头。
    方法：记住一个方框的 y，滚几格，再看它的 y 变了多少。
    """
    tiles = read_mastery_grid(reader)
    ref = next((t for t in tiles if is_visible(t)), None)
    if ref is None:
        return None
    y0, name = ref['y'], ref['name']
    for n in (3, 6, 10):
        scroll_page(n, down=True, at=grid_anchor(tiles))
        park_mouse()
        t2 = read_mastery_grid(reader)
        moved = next((t for t in t2 if t['name'] == name), None)
        if moved is None:
            continue
        d = y0 - moved['y']
        if d > 5:
            return d / float(n)
    return None


def scroll_to_tile(reader, name, px_per_notch=None, want_y=None, rounds=8):
    """
    把指定方框滚到视口里，返回它**最新**的记录（拿不到就返回 None）。

    为什么不按"一屏一屏"遍历：一屏只露 24 个，往下滚一格又跳过一行，
    永远漏掉几排。而且到底的时候浏览器会钳住滚动，一下子跳过好几行 ——
    这就是"下面还有很多没做"的真正原因。
    按方框逐个滚到位，覆盖率就是 100%。
    """
    if want_y is None:
        want_y = int(screen_size()[1] * 0.5)
    tiles = read_mastery_grid(reader)
    me = next((t for t in tiles if t['name'] == name), None)

    for _ in range(max(1, rounds)):
        if me is None:
            return None
        sh = screen_size()[1]
        if is_visible(me) and 60 < me['cy'] < sh - 60:
            return me
        dy = me['cy'] - want_y
        step = max(20.0, float(px_per_notch or 120.0))
        n = int(abs(dy) / step)
        n = max(1, min(n, 30))
        scroll_page(n, down=(dy > 0), at=grid_anchor(tiles))
        park_mouse()
        tiles = read_mastery_grid(reader)
        me = next((t for t in tiles if t['name'] == name), None)
    return me


def dump_page_text(reader, tag, path):
    """
    把当前页面的所有文字追加到一个文件里。

    用途：提交之后那一页（结果页/解析页）可能写着正确答案和得分明细 ——
    那是把正确率从"猜"变成"抄"的关键。先把它整页抓下来看有什么。
    """
    try:
        items = []
        try:
            items.extend(reader.read())
        except Exception:
            pass
        try:
            items.extend(reader.read_window())
        except Exception:
            pass
        seen, lines = set(), []
        for it in items:
            t = (it.get('text') or '').strip()
            if not t or t in seen:
                continue
            seen.add(t)
            lines.append(t)
        if not lines:
            return False
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f'\n\n===== {tag}  {time.strftime("%Y-%m-%d %H:%M:%S")} =====\n')
            for ln in lines:
                f.write(ln + '\n')
        return True
    except Exception:
        return False


_DUMP_COUNT = {'n': 0}


# ══════════════════════════════════════════════════════════════════
#  交卷后自动收录标准答案（借鉴 baiyi116/zhihuishu-auto-study）
# ══════════════════════════════════════════════════════════════════
# 思路：交完卷那一页（解析页/结果页）往往写着「正确答案：B」。
# 把它抄进 bank.json，下次同一题就是"照着抄"而不是"再猜一次" ——
# 这是把正确率真正推上去的唯一可持续办法。
#
# 和原实现的区别：
#   · 它用 stem 去空白后取前 60 字当键；我们用 norm()，跟查题走同一套归一化，
#     否则存进去的东西自己查不出来
#   · 它不看题目类型，直接存字母；我们对判断题做语义换算，避免 A/B 顺序
#     不同导致的系统性答反（我们踩过这个坑）
#   · 它只保存一份；我们按"题干 → 答案"合并进 bank.json，保留已有条目
ANSWER_GRAB_RE = re.compile(
    r'(?:正确答案|参考答案|正确选项)\s*(?:是|为|[:：])\s*'
    r'([A-Ha-h]{1,8}(?:\s*[,，、/]\s*[A-Ha-h])*)')
# 有些页面的判断题不写字母，直接写「正确答案：对 / 错 / √ / ×」
ANSWER_JUDGE_RE = re.compile(
    r'(?:正确答案|参考答案|正确选项)\s*[:：]?\s*(对|错|正确|错误|√|×|✓|✗|是|否)\s*$')
# 成绩页常见的题型标注
TYPE_HINT_RE = re.compile(r'(单选题|多选题|判断题|不定项)')


def parse_answer_lines(lines):
    """
    从一页文字里捞出 (题干, 答案) 对。

    这里最容易出错的是**配对错位**：页面上"正确答案"可能出现在题干之前，
    也可能某题题干没被识别出来。以前的写法是"记住最近一个像题干的文本"，
    扫完不重置 —— 于是一道只有答案没题干的题，会把答案盖到**上一题**头上，
    整组答案错位一格，题库里全是错的，下一遍一个都命中不了。

    现在的约束：
      · 一条题干只接受一次答案（已经配上的不再被后续答案覆盖）
      · 答案挂到最近一个"还没配对"的题干上
      · 同一题干出现多个不同答案时，保留第一个（同页里第一个通常是本页顺序）
    返回 [(stem, 'B'), ...]，已去重。
    """
    out = []
    used = set()          # 已经配好答案的题干（norm 后）
    seen_pairs = set()
    cur_stem = None

    def _attach(answer):
        """把答案挂到当前题干上；挂过就丢弃。"""
        nonlocal cur_stem
        if not cur_stem:
            return
        k = norm(cur_stem)
        if not k or k in used:
            return          # 这条题干已经有答案了，别覆盖
        used.add(k)
        pair = (k, answer)
        if pair in seen_pairs:
            return
        seen_pairs.add(pair)
        out.append((cur_stem, answer))

    for raw in lines or []:
        t = (raw or '').strip()
        if not t or len(t) > 300:
            continue

        m = ANSWER_GRAB_RE.search(t)
        if m:
            letters = re.sub(r'[^A-Ha-h]', '', m.group(1)).upper()
            if letters:
                _attach(letters)
            continue

        mj = ANSWER_JUDGE_RE.search(t)
        if mj:
            # 判断题文字答案：直接存「对」/「错」。
            # Solver.solve → targets_for 会把语义答案按**选项文本**去匹配，
            # 不受 A/B 顺序随机的影响（这正是我们踩过的坑）。
            word = '对' if mj.group(1) in ('对', '正确', '√', '✓', '是') else '错'
            _attach(word)
            continue

        # 选项行（A. xxx / A、xxx）不算题干
        if re.match(r'^\s*[A-Ha-h]\s*[.、．)）]', t):
            continue
        # 分数、按钮、导航这些也不算
        if t in ('提交', '下一题', '上一题', '返回', '确定', '取消'):
            continue
        if re.search(r'(得分|满分|掌握度|用时|正确率)', t):
            continue
        if 6 <= len(t) <= 200:
            cur_stem = t
    return out


def collect_answers_from_page(reader, solver, cfg, log=print):
    """
    交卷后立刻调用：把这一页上的标准答案收进题库。

    返回收录条数。任何异常都吞掉 —— 收答案是"锦上添花"，
    绝不能因为它把主流程搞挂。
    """
    try:
        if solver is None:
            return 0
        items = []
        for fn in (lambda: reader.read(), lambda: reader.read_window()):
            try:
                items.extend(fn() or [])
            except Exception:
                pass
        lines = []
        seen = set()
        for it in items:
            t = (it.get('text') or '').strip()
            if t and t not in seen:
                seen.add(t)
                lines.append(t)
        pairs = parse_answer_lines(lines)
        if not pairs:
            return 0
        added = solver.remember_answers(pairs)
        if added:
            log(f'    📥 收录了 {added} 道题的标准答案（题库共 {len(solver.bank)} 条）')
        return added
    except Exception:
        return 0


def read_result_pct(reader):
    """
    提交之后当前页面上显示的掌握度。

    交完卷会有一个结果页/弹窗，上面就写着这次的掌握度 —— 比退回列表再悬浮
    更直接，也更快（省一次滚动 + 一次悬浮）。读不到返回 None，
    调用方再退回用悬浮读。

    实测这一页的文字形如「本次掌握度 80%」或「掌握度：100%」，
    两种都吃，因为用的是同一个正则。
    """
    pages = []
    try:
        pages.append(reader.read())
    except Exception:
        pass
    try:
        pages.append(reader.read_window())
    except Exception:
        pass

    for items in pages:
        for it in items or []:
            m = MASTERY_PCT_RE.search(it['text'] or '')
            if not m:
                continue
            try:
                pct = int(m.group(1))
            except Exception:
                continue
            if 0 <= pct <= 100:
                return pct
    return None


def audit_greens(reader, stop, log, target_pct, names=None):
    """
    专门遍历一遍**绿色**方框，逐个核对是不是真满分。

    为什么非要有这一步：绿色是「掌握较好」这一档，80~100 共用一个颜色。
    做完一遍之后，光看"有没有绿的"根本不知道是不是满分。
    只能一个个悬浮、读百分比。

    返回 (核对个数, [(名字, 百分比), ...] 不满分的)。
    """
    checked, bad = 0, []
    tiles = read_mastery_grid(reader)
    order = sort_tiles_visual(tiles)
    if names is not None:
        order = [t for t in order if t['name'] in names]
    px = calibrate_wheel(reader)

    for t0 in order:
        if stop():
            break
        me = scroll_to_tile(reader, t0['name'], px)
        if not me:
            continue
        if tile_band(me) != 'green':
            continue
        checked += 1
        pct = read_mastery_pct(reader, me)
        park_mouse()
        if pct is not None and pct < target_pct:
            bad.append((t0['name'], pct))
            log(f'      · {t0["name"][:22]} 只有 {pct}%')
    return checked, bad


def _band_summary(bands):
    cnt = {}
    for b in bands.values():
        cnt[b] = cnt.get(b, 0) + 1
    parts = [f'{BAND_LABEL.get(k, k)} {v}'
             for k, v in sorted(cnt.items(), key=lambda kv: BAND_RANK.get(kv[0], 9))]
    return ' · '.join(parts) if parts else '（读不到颜色）'


PASS_SAFETY_LIMIT = 10      # "不限遍数"时的内部上限，纯粹防死循环


def resolve_max_passes(value, default=3):
    """
    把 mastery.max_passes 的配置值解释成 (实际遍数, 是否"不限")。

    约定：
      · 缺省 / None / 非法值 → 默认遍数（3）
      · 0 或负数            → 一直做到全绿，内部封顶 PASS_SAFETY_LIMIT 遍
      · 正整数              → 就是它
    以前是 `int(value or 3)`，填 0 会被 or 悄悄改成 3，"不限"根本没法表达。
    """
    if value is None:
        raw = int(default)
    else:
        try:
            raw = int(value)
        except (TypeError, ValueError):
            raw = int(default)
    if raw <= 0:
        return PASS_SAFETY_LIMIT, True
    return raw, False


def run_mastery_loop(cfg, should_stop=None, log=print, limit=None):
    """
    知识点掌握度主循环：方框 → 小测 → 提交 → 退回 → 下一个。

    目标不是"跑一遍"，是**全绿**。方框颜色就是掌握度分档
    （绿=全对 / 橙=一般 / 粉=薄弱 / 灰=没做过），所以：
    每遍只挑非绿的做，做完重扫一遍，还有非绿的就再来一遍，
    直到全绿或者到 max_passes。
    """
    stop = should_stop or (lambda: False)
    m = cfg.get('mastery') or {}
    stats = {'tiles': 0, 'todo': 0, 'done': 0, 'failed': 0, 'questions': 0,
             'submitted': 0, 'captcha': 0, 'passes': 0, 'stopped': False,
             'greens_checked': 0, 'greens_bad': 0,
             'bank': 0, 'ai': 0, 'miss': 0, 'unmap': 0,
             # 真的全部做完（不是被停、不是到上限、没有失败项）——
             # 自动关机只认这个标志
             'complete': False}

    reader = ScreenReader(cfg['browser_keyword'])
    if not reader.connect():
        log('❌ 连不上浏览器页面')
        return stats

    solver = Solver(cfg, log=log)
    clicker = Clicker(cfg)

    # 开跑前先看额度 —— 0 次就别浪费时间去滚页面了
    if not preflight_quota(cfg, log=log):
        return stats

    if not looks_like_mastery(reader.read()):
        # 上次可能就停在某个知识点的小测页上（提交完没退出去就关了窗口）。
        # 这时候不该直接报错让人手动处理 —— 先自己试着退回来。
        items = reader.read()
        if looks_like_mastery_exam(items) or looks_like_exam(items):
            if cfg['dry_run']:
                log('⚠ 干跑不会退出小测，请先手动回到知识点方框列表再体检')
                return stats
            log('↩ 当前停在小测页，先试着退回方框列表…')
            if exit_mastery_exam(reader, clicker, cfg, stop, log):
                log('   ✅ 退回来了，继续')
            else:
                log('❌ 退不回方框列表 —— 请手动点浏览器后退，回到那一页再开始')
                return stats
        else:
            log('❌ 当前页不是「知识点掌握度」页')
            log('   先切到 课程 → 掌握度（一堆方框那页）再开始')
            return stats

    tiles = read_mastery_grid(reader, log=log)
    stats['tiles'] = len(tiles)
    if not tiles:
        log('❌ 一个知识点方框都没识别到（页面结构变了？先跑 --probe 看读到什么）')
        return stats

    chapters = []
    for t in tiles:
        if not chapters or chapters[-1] != t['chapter']:
            chapters.append(t['chapter'])
    log(f'✅ 识别到 {len(tiles)} 个方框，{len(chapters)} 个章节')
    log('   章节: ' + ' / '.join((c or '?') for c in chapters[:10])
        + (' …' if len(chapters) > 10 else ''))

    state = load_mastery_state(cfg)
    done = set(state.get('done') or [])
    skip_done = bool(m.get('skip_done', True))
    redo_till_green = bool(m.get('redo_till_green', True))
    priority = (m.get('priority') or 'worst').lower()
    # max_passes：0 或负数 = "一直做到全绿"，内部给一个安全上限防死循环。
    # 缺省/None = 默认 3 遍。
    # 以前写的是 `int(... or 3)`，填 0 会被 `or` 悄悄改成 3，等于没法表达"不限"。
    max_passes, passes_unlimited = resolve_max_passes(m.get('max_passes', 3))
    target_pct = int(m.get('target_pct', 100) or 100)
    # 同一个知识点最多当场重做几次。够把"差一题"补上，又不至于死磕。
    max_attempts = max(1, int(m.get('max_attempts', 3) or 3))
    cap = int(limit if limit is not None else (m.get('limit_per_run') or 0))

    if cfg['dry_run']:
        # 干跑 = 把"这一遍会做什么"完整算出来给你看，不动鼠标答题。
        # 必须**逐屏**做，不能一次性扫全部 114 个：
        # 屏幕上只有二十来个方框，剩下 90 个在视口外，根本没有像素可读。
        # （之前就是一次性扫，结果 90 个全报"读不到颜色"，看着像坏了。）
        if not reader.bring_to_front():
            log('❌ 浏览器拉不到前台，读不到颜色 —— 先手动切到浏览器')
            return stats
        park_mouse()

        scroll_page_top(reader)
        order = sort_tiles_visual(read_mastery_grid(reader))
        px = calibrate_wheel(reader)
        log(f'（干跑：只体检不答题）共 {len(order)} 个方框，逐个滚到眼前'
            + (f'（滚轮一格 ≈ {int(px)}px）' if px else ''))
        rows = []
        for i, t0 in enumerate(order, 1):
            if stop():
                break
            me = scroll_to_tile(reader, t0['name'], px)
            if not me:
                log(f'   [{i:3d}] ✗ 滚不到 {t0["name"][:22]}')
                continue
            b = tile_band(me)
            pct = None
            if b != 'grey':
                pct = read_mastery_pct(reader, me)
                park_mouse()
            if b == 'grey':
                verdict = '要做'
            elif pct is None:
                verdict = '要做（读不到%）' if b != 'green' else '不确定（读不到%）'
            elif pct >= target_pct:
                verdict = '跳过（满分）'
            else:
                verdict = f'要做（只有{pct}%）'
            rows.append((me, b, pct, verdict))
            log(f'   [{i:3d}] {BAND_LABEL.get(b, b or "?"):<8s} '
                f'{(str(pct) + "%") if pct is not None else "   -":>5s}  '
                f'{verdict:<16s} {me["name"][:26]}')

        todo_n = sum(1 for r in rows if r[3].startswith('要做'))
        full_n = sum(1 for r in rows if r[3].startswith('跳过'))
        unk_n = sum(1 for r in rows if '读不到' in r[3] or '不确定' in r[3])
        log(f'\n体检结果：体检 {len(rows)}/{len(order)} 个，'
            f'要做 {todo_n}，满分跳过 {full_n}'
            + (f'，读不到 {unk_n}' if unk_n else ''))
        if len(rows) < len(order):
            log(f'⚠ 有 {len(order) - len(rows)} 个没滚到，那几个会漏')
        return stats

    if not reader.bring_to_front():
        log('❌ 浏览器拉不到前台 —— 被别的窗口盖着（游戏 / 全屏视频 / 别的应用）')
        log('   这个模式是真的在点鼠标，盖着就会点到别人身上，所以不往下走')
        log('   手动切到浏览器再开始')
        return stats
    park_mouse()

    attempted = 0
    pass_no = 0
    # 打不开的方框（多半是「免考」那种没有提升按钮的）。
    # 记下来，后面几遍别再拿它浪费时间。
    give_up = set()
    all_green = False
    halt = False

    while pass_no < max_passes and not all_green and not halt:
        if stop():
            stats['stopped'] = True
            break
        pass_no += 1
        stats['passes'] = pass_no
        pass_todo = 0
        seen_pass = set()      # 相邻两屏会重叠，同一个方框本遍只做一次

        # 114 个方框比一屏高得多。**按方框逐个滚到眼前**，不要一屏一屏翻：
        # 一屏只露 24 个，滚一格又跳过一行，到底时浏览器还会钳住滚动
        # 一下子跨过好几排 —— 实测 12 屏只走到 100/114，剩下的永远漏掉。
        scroll_page_top(reader)
        order = sort_tiles_visual(read_mastery_grid(reader, log=log))
        log(f'── 第 {pass_no} 遍：{len(order)} 个方框，按页面顺序逐个处理')
        px = calibrate_wheel(reader)
        if px:
            log(f'   滚轮标定：一格 ≈ {int(px)} px')
        else:
            log('   滚轮标定失败，用默认步长')

        for i, t0 in enumerate(order, 1):
            if stop():
                stats['stopped'] = True
                halt = True
                break
            if halt:
                break
            if t0['name'] in give_up or t0['name'] in seen_pass:
                continue
            seen_pass.add(t0['name'])

            me = scroll_to_tile(reader, t0['name'], px)
            if not me:
                log(f'   [{i}/{len(order)}] ✗ 滚不到「{t0["name"][:20]}」')
                continue

            b = tile_band(me)
            pct = None
            if b != 'grey':
                pct = read_mastery_pct(reader, me)
                park_mouse()

            if b == 'grey':
                pass                                    # 遗漏点 0 分，要做
            elif b == 'green' and pct is None:
                continue                                # 绿色读不到 %，按 80~100 放行
            elif pct is not None and pct >= target_pct:
                continue                                # 满分，跳过
            elif pct is None and b != 'green':
                pass                                    # 其它颜色读不到 → 宁可做一次
            elif pct is not None and pct < target_pct and b == 'green':
                log(f'   · {me["name"][:20]} 是绿的但只有 {pct}%，要做')

            if (not redo_till_green) and skip_done and me['name'] in done:
                continue
            if cap > 0 and attempted >= cap:
                log(f'已经做了 {attempted} 个（上限 {cap}），停')
                halt = True
                break

            tag = BAND_LABEL.get(b, b or '?')
            if pct is not None:
                tag += f' {pct}%'
            log(f'── [{pass_no}·{i}/{len(order)}] {tag} · '
                f'{me["chapter"] or "?"} · {me["name"]} ──')
            stats['todo'] += 1
            pass_todo += 1

            # 一个方框可能要做好几次才满分。**当场重做**，不再等下一遍 ——
            # 跑一趟就把 114 个全部做完，而不是反复重跑。
            settled = False
            skip_tile = False
            # status 必须在这里先初始化。下面有两条 break 路径
            # （方框已是绿的 / 打不开）在 solve_mastery_exam() 之前就跳出，
            # 等到后面才赋值的话，第一轮就 UnboundLocalError ——
            # 只要有一个方框打不开就整趟崩掉，用户看到的就是这个。
            status = ''
            for attempt in range(1, max_attempts + 1):
                if stop() or halt:
                    break
                if attempt > 1:
                    log(f'    ↻ 掌握度没到 {target_pct}%，当场重做（第 {attempt} 次）')
                    again = scroll_to_tile(reader, me['name'], px)
                    if again:
                        me = again

                if not open_mastery_tile(reader, clicker, me, cfg, stop, log):
                    now = tile_band(me)
                    if now == 'green':
                        log('    · 这个方框已经是绿的，跳过')
                        skip_tile = True
                        break
                    stats['failed'] += 1
                    give_up.add(me['name'])
                    log(f'    ✗ 打不开（{BAND_LABEL.get(now, now)}），不再试它')
                    # 这里以前也按了一下 Esc。但紧接着就会判断"不在列表就
                    # 退回来"，而智慧树把 Esc 绑成了路由回退 —— 于是 Esc 退一页、
                    # exit_mastery_exam 再退一页，连退两页，看起来像"自己返回了
                    # 上一个界面"。Esc 去掉，只保留下面这一个判断。
                    sleep_interruptible(0.4, stop)
                    if not looks_like_mastery(reader.read()):
                        log('    · 页面不在方框列表，先退回来再继续')
                        if not exit_mastery_exam(reader, clicker, cfg, stop, log):
                            log('✗ 回不到方框列表 —— 停在这里，不往下盲点')
                            stats['stopped'] = True
                            halt = True
                        else:
                            skip_tile = True
                    else:
                        skip_tile = True
                    break

                attempted += 1
                status, nq = solve_mastery_exam(reader, clicker, solver, cfg, stop, log)
                stats['questions'] += nq
                if status == 'submitted':
                    stats['submitted'] += 1
                elif status == 'captcha':
                    stats['captcha'] += 1
                if status == 'stopped':
                    stats['stopped'] = True

                # 额度用完 → 整个模式停手，别把剩下几十个方框白跑一遍
                if getattr(solver, 'quota_exhausted', False):
                    log('⛔ 额度用完了，整个模式停手')
                    stats['stopped'] = True
                    halt = True
                    break

                # 交完卷**先就地读结果页**上的掌握度 —— 这一步最省事，
                # 省掉"退回去 + 再滚过来 + 再悬浮"三个动作。
                result_pct = read_result_pct(reader)

                # 不管成没成，都得先退出来 —— 否则下一个方框根本点不到
                if not exit_mastery_exam(reader, clicker, cfg, stop, log):
                    log('✗ 退不回方框列表 —— 停在这里，不往下盲点了')
                    stats['failed'] += 1
                    stats['stopped'] = True
                    halt = True
                    break

                now = None
                if result_pct is None:
                    fresh = locate_tile_now(reader, me['name'])
                    now = tile_band(fresh) if fresh else None
                    result_pct = read_mastery_pct(reader, fresh) if fresh else None
                    park_mouse()

                if result_pct is not None and result_pct >= target_pct:
                    settled = True
                    stats['done'] += 1
                    log(f'    ✅ 掌握度 {result_pct}%（满分）')
                    if me['name'] not in done:
                        done.add(me['name'])
                        state.setdefault('done', []).append(me['name'])
                    state['failed'] = [x for x in (state.get('failed') or [])
                                       if x != me['name']]
                    break

                if result_pct is None:
                    if now is None:
                        now = tile_band(me)
                    if now == 'green':
                        # 读不到数字但确实变绿了。绿色最低也有 80%，
                        # 先当过了，但要说清楚 —— 不然又变成"为什么算了"。
                        settled = True
                        stats['done'] += 1
                        log('    ⚠ 读不到百分比，按颜色算过了（绿色 = 80~100 档）')
                        if me['name'] not in done:
                            done.add(me['name'])
                            state.setdefault('done', []).append(me['name'])
                    else:
                        log(f'    ⚠ 读不到百分比，颜色是{BAND_LABEL.get(now, now or "未知")}')
                    break

                log(f'    ⚠ 掌握度 {result_pct}%，没到 {target_pct}%')
                if status != 'submitted':
                    break
                if attempt >= max_attempts:
                    log(f'    这个点已经做了 {max_attempts} 次还没满分，先放过')
                    break

            save_mastery_state(cfg, state)

            if halt or stats['stopped']:
                break
            if not settled and not skip_tile:
                stats['failed'] += 1
                if me['name'] not in (state.get('failed') or []):
                    state.setdefault('failed', []).append(me['name'])
                save_mastery_state(cfg, state)

            if status == 'captcha' and m.get('stop_on_captcha', True):
                log('⏹ 碰到验证码，整个模式停手 —— 你点完再继续')
                stats['stopped'] = True
                halt = True
                break
            if status == 'stopped':
                halt = True
                break

            # 刚退回列表时 DOM 还在重排，紧接着悬浮多半触发不了 tooltip。
            if not sleep_interruptible(max(1.0, cfg['interval_ms'] / 1000.0), stop):
                stats['stopped'] = True
                halt = True
                break

        if halt or stats['stopped']:
            break

        # ── 本遍做完，专门核一遍绿色方框 ──
        # 绿色 = 80~100 一档，光看颜色不知道满不满，必须逐个读百分比。
        scroll_page_top(reader)
        log('── 核对绿色方框（绿色是 80~100 的区间，逐个读百分比）──')
        checked, bad = audit_greens(reader, stop, log, target_pct)
        stats['greens_checked'] += checked
        if bad:
            log(f'   ⚠ 核对 {checked} 个绿色，{len(bad)} 个没到 {target_pct}%')
            for n, p in bad[:12]:
                log(f'      · {n[:24]} {p}%')
            if len(bad) > 12:
                log(f'      … 其余 {len(bad) - 12} 个略')
            stats['greens_bad'] = len(bad)
            if not redo_till_green:
                log('   redo_till_green 关着，不做第二遍')
                break
        else:
            log(f'   ✅ 核对 {checked} 个绿色，全部达到 {target_pct}%')
            if give_up:
                log(f'   注意：还有 {len(give_up)} 个方框打不开（免考之类），没参与核对')
                log('   除了这些，能做的都满分了 —— 收工')
            else:
                log('🎉 全部满分，收工')
            all_green = True
            # 只有走到这里才算"真的做完了"：没有被停、没到次数上限、
            # 核对过的绿色全部达标。打不开的方框（免考之类）不算失败 ——
            # 我们确实做不了它，留着记录但依然算收工。
            stats['complete'] = True
            stats['give_up'] = len(give_up)
            break

        if pass_no >= max_passes:
            if passes_unlimited:
                log(f'已经做了 {pass_no} 遍（内部安全上限 {max_passes}），还没全绿，先停')
            else:
                log(f'已经做了 {pass_no} 遍；到 max_passes={max_passes} 上限，先停')
            # 说清楚"还剩什么" —— 只说"到上限了"用户不知道该怎么办
            if bad:
                log(f'   还有 {len(bad)} 个方框没到 {target_pct}%：')
                for n, p in bad[:8]:
                    log(f'      · {n[:24]} {p}%')
                if len(bad) > 8:
                    log(f'      … 其余 {len(bad) - 8} 个略')
                log('   想让它继续做完：把 config.json 里 mastery.max_passes 调大')
                log('   （填 0 = 一直做到全绿），或调大 mastery.max_attempts')
                log('   （同一个方框当场重做的次数）。也可以再点一次「开始」，')
                log('   已满分的方框会自动跳过，只补剩下的。')
            break

    stats['bank'] = solver.stats['bank']
    stats['ai'] = solver.stats['ai']
    stats['miss'] = solver.stats['miss']
    stats['unmap'] = solver.stats.get('unmap', 0)
    log(f'合计: {stats["passes"]} 遍 · 提交 {stats["submitted"]} · 变绿 {stats["done"]} · '
        f'失败 {stats["failed"]} · {stats["questions"]} 道题 · 题库 {stats["bank"]} · '
        f'AI {stats["ai"]} · 未命中 {stats["miss"]} · 映射失败 {stats["unmap"]}')
    if stats['greens_checked']:
        log(f'      核对绿色 {stats["greens_checked"]} 次，其中不满分 {stats["greens_bad"]} 个')
    if stats['stopped']:
        log('      被手动停止')
    # 最后一句话给个明确结论，别让人自己从一堆数字里猜到底做完没有
    if stats['complete']:
        log('✅ 这一趟做完了')
    elif stats['stopped']:
        log('⏹ 提前停止，没做完')
    elif stats['greens_bad']:
        log(f'⚠ 没做完：还有 {stats["greens_bad"]} 个方框没到 {target_pct}%'
            f'（再点一次「开始」会只补这些）')
    else:
        log('⚠ 没做完：再点一次「开始」继续（已满分的会自动跳过）')
    return stats


# ══════════════════════════════════════════════════════════════════
#  完成后自动关机
# ══════════════════════════════════════════════════════════════════
# 设计上只有一条铁律：**只认"真的做完了"**。
# 被终止、出错、额度用完、到次数上限、碰到验证码 —— 一律不关。
# 并且给足反悔时间，窗口里明确告诉用户怎么取消。
SHUTDOWN_COUNTDOWN = 60      # 默认延后 60 秒，够看到提示并反悔


def shutdown_blocker(stats):
    """
    该不该关机？返回 (yes, 原因)。

    把判断集中在一个地方，方便测试，也方便以后加条件。
    """
    if not isinstance(stats, dict):
        return False, '没有任务结果'
    if not stats.get('complete'):
        return False, '任务没有真正做完'
    if stats.get('stopped'):
        return False, '任务被手动停止'
    if stats.get('dry_run'):
        return False, '干跑不关机'
    return True, '全部完成'


def schedule_shutdown(log=print, delay=None):
    """
    安排关机。返回 True 表示已下达关机命令。

    用系统自带的 shutdown.exe，不是直接调 API —— 这样用户还能用
    `shutdown /a` 取消，也能在系统托盘看到倒计时提示。
    """
    secs = int(delay if delay is not None else SHUTDOWN_COUNTDOWN)
    secs = max(0, secs)
    try:
        cmd = ['shutdown', '/s', '/t', str(secs),
               '/c', f'智慧树助手：任务已完成，{secs} 秒后关机。要取消就运行 shutdown /a']
        # 某些系统策略会禁止关机，失败要能报出来，不能假装成功
        p = subprocess.run(cmd, capture_output=True, timeout=15)
        if p.returncode == 0:
            log(f'⏻ 任务完成，{secs} 秒后自动关机')
            log(f'   要取消：运行 shutdown /a（或点开始菜单 → 电源）')
            return True
        err = (p.stderr or b'').decode('gbk', 'replace').strip()[:120]
        log(f'⚠ 自动关机命令被系统拒绝：{err or "权限不足"}')
        return False
    except FileNotFoundError:
        log('⚠ 找不到 shutdown 命令，跳过自动关机')
        return False
    except Exception as e:
        log(f'⚠ 自动关机失败：{type(e).__name__}: {e}')
        return False


def cancel_shutdown(log=print):
    """取消已经安排的关机。"""
    try:
        p = subprocess.run(['shutdown', '/a'], capture_output=True, timeout=10)
        if p.returncode == 0:
            log('✔ 已取消自动关机')
            return True
    except Exception:
        pass
    return False


# ══════════════════════════════════════════════════════════════════
def main():
    ap = argparse.ArgumentParser(description='智慧树独立答题程序（无注入）')
    ap.add_argument('--config', default='config.json', help='配置文件')
    ap.add_argument('--dry-run', action='store_true', help='只识别不点击')
    ap.add_argument('--probe', action='store_true', help='诊断：打印读到什么')
    ap.add_argument('--once', action='store_true', help='只处理当前一屏')
    ap.add_argument('--mastery', action='store_true',
                    help='知识点掌握度模式：方框 → 小测 → 提交 → 退回 → 下一个')
    ap.add_argument('--limit', type=int, default=None,
                    help='本次最多跑几个知识点（覆盖 mastery.limit_per_run）')
    ap.add_argument('--calibrate-colors', action='store_true',
                    help='打印每个方框的绿度，用来校准 绿/灰 阈值')
    ap.add_argument('--yes', action='store_true',
                    help='跳过开跑前的确认提示')
    ap.add_argument('--check-bank', action='store_true',
                    help='只检查题库（bank.json）有没有坏数据，不开浏览器')
    ap.add_argument('--fix-bank', action='store_true',
                    help='检查题库并删掉可疑条目（会覆盖 bank.json）')
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.dry_run:
        cfg['dry_run'] = True
    if args.mastery:
        cfg['mode'] = 'mastery'

    if args.calibrate_colors:
        probe_colors(cfg)
        return

    if args.probe:
        probe_mode(cfg)
        return

    # 题库自检：不开浏览器、不动鼠标，只读 bank.json
    if args.check_bank or args.fix_bank:
        solver = Solver(cfg, log=print)
        total, bad = solver.audit_bank(verbose=True)
        if args.fix_bank:
            n = solver.drop_bad_entries()
            print(f'\n已删除 {n} 条可疑记录，剩下 {len(solver.bank)} 条')
            print(f'文件：{resolve_side_file(cfg.get("bank_path"), "bank.json")}')
        else:
            print(f'\n共 {total} 条，可疑 {len(bad)} 条')
            if bad:
                print('加 --fix-bank 可以自动删掉它们（会先备份成 bank.json.bak）')
        return

    # Ctrl+C 走"优雅收手"：把 stop 标志置起来，当前这一步做完就停，
    # 而不是把鼠标扔在半路（正在答题时被硬中断，界面会停在半截状态）。
    stop_flag = {'v': False}

    def _on_sigint(signum, frame):
        if stop_flag['v']:
            raise KeyboardInterrupt        # 第二次按 = 立刻退
        stop_flag['v'] = True
        print('\n⏹ 收到 Ctrl+C，正在收手……（再按一次强制退出）', flush=True)

    try:
        signal.signal(signal.SIGINT, _on_sigint)
    except Exception:
        pass

    mode = (cfg.get('mode') or 'exam').lower()
    if mode in ('mastery', 'kp', '掌握度') and not cfg['dry_run'] and not args.yes:
        print('即将开始「知识点掌握度」模式：')
        print('  · 会自动点开方框、答题、**自动提交**、退回列表、继续下一个')
        print('  · 提交不可逆；绿色（已完成）的方框会跳过')
        print('  · 随时按 Ctrl+C 停止')
        try:
            if input('继续吗？[y/N] ').strip().lower() not in ('y', 'yes', '是'):
                print('已取消')
                return
        except (EOFError, KeyboardInterrupt):
            print('\n已取消')
            return

    run_mode(cfg, once=args.once, limit=args.limit,
             should_stop=lambda: stop_flag['v'])


if __name__ == '__main__':
    main()
