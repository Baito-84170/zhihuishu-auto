# 智慧树助手（独立版）

一个不注入浏览器的智慧树自动答题工具。读屏靠 Windows UIA（只读无障碍树），
点击靠真实鼠标事件 —— 页面上不加任何脚本、不改网络请求，所以不会碰前端的反作弊检测。

**[⬇ 下载免安装包（21 MB）](https://github.com/Baito-84170/zhihuishu-auto/releases/latest)**
—— 解压双击 `启动.cmd`，不需要装 Python。

> 这里只介绍 `standalone/` 这个独立版。更细的技术说明见
> [standalone/README.md](standalone/README.md)。

## 它能做什么

**常规考试模式** —— 一场考试/作业，逐屏识别题目、答题、翻页，最后一题自动提交。

**知识点掌握度模式** —— 掌握度页面上几十上百个方框，每个是一份独立小测。
程序把方框逐个滚到眼前、悬浮读精确百分比；不到 100% 的当场重做，
一趟跑完，而不是反复重跑。

## 为什么不是浏览器插件

插件要往页面里注入脚本、改 DOM，这是最容易被检测到的做法。

这个版本只用两种手段：`uiautomation` 读 Windows 无障碍树拿到文字和坐标，
`pyautogui` 发真实的鼠标/键盘事件。对网页来说，操作者就是一个人。

## 界面

同一份界面，三种形态：

| 形态 | 启动 | 适合 |
|---|---|---|
| 便携包 | `启动.cmd` | **推荐**，双击即用，不用装 Python |
| 源码 | `python zhs_desktop.py` | 想改代码 |
| 命令行 | `python zhs_standalone.py` | 调试、批量 |

窗口基于 pywebview，支持置顶，跑的时候可以盖在浏览器上面看日志。

## AI：两条路，二选一

答题必须调大模型，这是唯一花钱的地方。首次启动向导会让你选：

**用自己的 API key（免费）**
去 platform.deepseek.com 注册，充 10 块够做上千道。key 只写进本机
`config.json`，不上传、不打进安装包。

**买额度码（5 元 / 300 次）**
不想注册就买码，形如 `ZHS-XXXX-XXXX`，填进去就能用。
300 次大约够做 60 个知识点，界面上随时能看到还剩多少次。

两种方式功能完全一样，区别只是模型的账算谁的。

作者的 DeepSeek key 只存在中转服务端，客户端拿到的是**额度码**不是 key ——
反编译客户端、抓包，都拿不到那把 key。

## 快速开始

**便携包**

1. 解压 `ZHS-Assistant-Portable.zip`（约 22 MB）
2. 双击 `启动.cmd`
3. 首次启动按向导选 AI 来源
4. 浏览器切到题目页 → 点「扫描」确认识别 → 点「干跑」看计划 → 点「开始」

不需要装 Python，用的是内嵌运行时。

**源码**

```bash
pip install -r standalone/requirements.txt
cd standalone
python zhs_desktop.py            # 图形界面
python zhs_standalone.py --probe # 命令行诊断：看看读到了什么
```

## 目录

```
standalone/
├── zhs_standalone.py     核心：读屏、识别题目、答题、翻页、提交
├── zhs_desktop.py        pywebview 窗口外壳
├── zhs_web.py            本地 HTTP 控制台（界面后端）
├── zhs_gui.py            tkinter 备用界面
├── webui.html            界面（向导、日志、模式切换）
├── test_standalone.py    227 条纯逻辑单测
├── relay/                额度中转（作者侧，部署在服务器）
│   ├── serve.py          一码一额，SQLite 持久化
│   ├── codes.py          发码 / 查余量 / 作废
│   └── test_relay2.py    22 条端到端测试
├── fixture/quiz.html     本地页面试题夹具
└── README.md             完整技术文档
```

## 硬性限制

- **只支持 Windows**（UIA 是 Windows 的东西）
- **浏览器窗口必须可见**，不能最小化、不能被别的窗口盖住
- **题目页必须是当前激活的标签页** —— Chromium 的 UIA 树里只有激活标签页有节点
- 不支持纯文字问答题（作文、简答），只做客观题
- 页面冒出验证码时会停手，交给人点

## 测试

```bash
cd standalone && python test_standalone.py     # 227 条
cd standalone/relay && python test_relay2.py   # 22 条
```

## 历史

仓库里还留着早期浏览器脚本版本（`zhihuishu-auto.user.js`、`bundles/`、`hyperos4/`），
已被独立版取代，不再维护。
