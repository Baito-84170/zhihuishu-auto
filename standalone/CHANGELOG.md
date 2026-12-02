# 更新记录

## v1.0.2

**修「窗口自己消失、在屏幕右边飞来飞去」**

原因是**开了多个实例**。`启动.cmd` 那个黑框要等 3 秒才关，看着像没启动成功，
顺手再点一次 —— 于是两个进程、两个窗口，都用 `on_top=True` 摆在右侧同一个位置。
两个都置顶的窗口会互相顶：点谁谁上去，另一个立刻盖回来，看起来就是
"窗口自己在隐藏、在飞"。

- 加**命名互斥体**单实例：第二次启动不再开窗，而是把已有窗口提到前台
  （跨进程也认，测试里真的开了一个子进程去抢）
- 窗口摆位按显示器**工作区夹紧**：以前是 `屏幕宽 - 窗口宽 - 40` 硬算，
  高 DPI / 副屏（含负坐标）上可能算到屏幕外，用户只看到一条边
- 置顶开关不再靠 `FindWindowW(精确标题)`：页面 `<title>` 会覆盖标题栏，
  精确匹配常常落空，开关看着像坏了。改成"标题前缀 + 本进程 PID"枚举
- 新增 `运行日志.log`：记版本、pid、端口、工作区、窗口坐标，
  再出问题直接把文件发过来，不用靠猜

## v1.0.1

**核心修复：原生窗口起不来（`.NET` 本身没问题）**

那台笔记本弹的是：

```
webview.errors.WebViewException: You must have pythonnet installed in order to use pywebview.
```

看着像没装 .NET，实际是包里少了三个东西，按报错链一层层挖出来的：

1. `runtime\Lib\site-packages\clr.py` —— pythonnet 装的 5 行 shim，根本没打进包。
   没有它 `import clr` 直接 `ModuleNotFoundError`。
2. `cffi` / `pycparser` / `_cffi_backend.cp314-win_amd64.pyd` —— `clr_loader.netfx`
   里 `import cffi`，缺了它 pythonnet 会抛
   `Failed to create a default .NET runtime ... netfx` —— **这句才是误导人的地方**，
   它把"缺 Python 包"说成了"缺 .NET"。
3. `python314._pth` 里的 `import site` 把 `%APPDATA%\Python\...\site-packages`
   也加进了 `sys.path`，于是开发机上这三个文件从用户目录读得到，
   本地自检"全部通过"，换台干净机器立刻崩。

修完之后 `import clr` 全程只依赖包内文件，`.NET` 一次都没报错。

**其它**

- 启动失败不再静默：`pythonw` 没有控制台，现在任何异常都弹 MessageBox +
  写 `启动失败.log`，并针对缺 pywebview / 缺核心库 / 建窗失败给具体提示
- 新增 `环境自检.cmd` / `排错启动.cmd`
- 原生窗起不来时自动降级：Edge `--app` 独立窗口（置顶可用）→ 默认浏览器
- 启动前清掉下载 zip 带来的 MOTW，避免 SmartScreen 无声拦下 `pythonw.exe`
- **打包闸门**：`pack_release.py` 现在会在禁用用户 site-packages 的环境下
  跑一遍自检，缺件直接出不了包；自检还会校验每个模块是否真在包内

## v1.0.0

首个可分发版本。免安装包，解压双击 `启动.cmd` 即可。
