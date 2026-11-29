# 智慧树自动答题工具

三端方案：**电脑浏览器**（最稳）、**小米 HyperOS 4 手机**（无障碍）、**本地题库服务**（两者共用）。

---

## ⚠️ 重要：考试/作业页请用独立版

浏览器脚本（下面第 1 节描述的方案）**会被智慧树的考试页检测到**，弹出「检测到异常脚本，请关闭插件」。

原因很直接——脚本会创建浮层 DOM、设置 `window.ZHS`、hook `XHR/fetch`、改写选项 class，这些全在反作弊扫描范围内。

**考试/作业页请改用 `standalone/` 里的独立程序**：不注入、不装扩展，用 Windows UIA 从浏览器**外部**读屏 + `SendInput` 发真实鼠标事件，页面察觉不到。

```powershell
cd standalone
pip install -r requirements.txt
python zhs_standalone.py --probe     # 先确认能读到题目
```

详见 [standalone/README.md](standalone/README.md)。

浏览器脚本仍可用于**学习页的随堂练习**（那页没有强检测，且已实测可用）。

---

## 0. 先说清楚一件事

智慧树有反作弊埋点。我在页面里抓到了两个真实接口：

```
studyservice-api.zhihuishu.com/gateway/t/v1/cheat/exceptionActionDetail   ← 异常行为上报
studentexam-api.zhihuishu.com/studentExam/gateway/t/v1/app/queryIsLimitFlow ← 限流检测
```

也就是说：**切屏、点击节奏异常、后台运行**都可能被记录。所以这套工具的设计原则是——

- 默认**干跑模式**（只标注不点击），先确认识别正确
- 每次点击之间有 `900ms` 间隔，不是瞬间刷完
- 不在考试模式下自动提交（`autoSubmit` 默认关）
- 随堂练习 / 章节测试这类**日常习题**用最合适；正式考试建议只当"辅助核对"

---

## 1. 电脑浏览器版（推荐先跑通这个）

### 三步上手

**第一步**：装 Tampermonkey（油猴）
- Edge: <https://microsoftedge.microsoft.com/addons> 搜 Tampermonkey
- Chrome: 应用商店搜 Tampermonkey

**第二步**：装脚本
1. 点 Tampermonkey 图标 → 添加新脚本
2. 清空编辑器，把 `zhihuishu-auto.user.js` 全部内容粘进去
3. `Ctrl+S` 保存

**第三步**：用
1. 打开智慧树的习题页（学习页 / 作业页 / 考试页都行）
2. 右上角出现蓝色面板「智慧树答题 v2」
3. 先点 **「扫描」** —— 看控制台（F12）里认出的题目对不对
4. 对了再关掉 **「干跑」**，点 **「开始」**

### 面板按钮

| 按钮 | 作用 |
|---|---|
| 扫描 | 只识别题目，打印到控制台，不改任何东西 |
| 点开入口 | 自动点开"测试/随堂练习"入口 |
| 接口数据 | 把拦截到的题目和请求打到控制台 |
| 开始 | 按当前模式作答 |

### 三种答题通道

**通道 A · 接口拦截（更稳）**

脚本在 `document-start` 就挂上 XHR/fetch 钩子，专门盯这几个智慧树真实接口：

| 接口 | 作用 |
|---|---|
| `popupAnswer/lessonPopupExam` | 取随堂测验题目 |
| `popupAnswer/batchSaveLessonPopupExamSaveAnswer` | 保存答案 |
| `isCheckAnswer` | 是否核对答案 |
| `findExamCorrectType` | 正确答案类型 |
| `aitraining/exampaperByQuery` | AI 训练题取卷 |
| `exam/start` · `exam/submit` | 考试开始 / 交卷 |

如果接口响应里带了 `correctAnswer` / `answer` 字段，脚本会直接拿来用，**不需要题库**。
（我用你的账号实测过：`findExamCorrectType` 返回 `data:"0"`，说明当前策略不直接下发答案，所以要走通道 C。）

**通道 B · DOM 解析（兜底）**

不管接口有没有答案，脚本都会解析页面 DOM：找题干、抓选项、判断题型（单选/多选/判断/填空），然后按下面顺序找答案。

**通道 C · AI 实时解题（主力）**

接口不下发答案时，**由大模型现算**。查找顺序：

```
接口自带答案 → 本地题库 → 页面隐藏答案 → 模糊匹配 → AI 现算
```

前面几级都是本地/免费命中，只有都没命中才花钱调 AI，并且**同题只问一次**（`localStorage` 缓存）。

### 配置 AI

面板里勾上「AI 实时解题」，填三样：

| 字段 | DeepSeek | 豆包(火山方舟) | 通义千问 |
|---|---|---|---|
| 接口地址 | `https://api.deepseek.com/chat/completions` | `https://ark.cn-beijing.volces.com/api/v3/chat/completions` | `https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions` |
| 模型 | `deepseek-chat` | `doubao-pro-32k` | `qwen-plus` |
| Key | 各自控制台申请 | 同左 | 同左 |

都是 **OpenAI 兼容格式**，换哪家只改这两行。

**提示词是工程化的**，不是随便问：

```
你在解答一道大学课程的单选题。

题目：<题干>

选项：
A. xxx
B. xxx

这是单选题。输出唯一正确选项的字母（例如 A）。

严格要求：只输出答案字母，不要任何解释、标点、空格或多余文字。无法确定时只输出 UNKNOWN。
```

`temperature: 0`、`max_tokens: 32`，把输出压到最短。解析器还做了容错：模型回 `A`、`答案：A`、`The answer is A`、判断题回 `正确/错误/√/×` 都能正确映射（这条有 20 项单测覆盖）。

### AI 直连被 CORS 挡住怎么办

浏览器直连第三方 API 有时会被 CORS 拦。两个办法：

1. **脚本已经默认用 `GM_xmlhttpRequest`**（油猴特权请求，绕过 CORS），多数情况够用
2. 还不行就勾「走本地代理」——把 key 放在电脑上，浏览器只和本机 `bank-server` 说话：

```powershell
$env:AI_API_KEY="sk-你的key"
python hyperos4/bank-server.py --port 8899
```

然后面板勾「走本地代理」，key 输入框留空即可。**这个方式 key 不进浏览器，更安全。**

### 控制台快捷键

```js
ZHS.scan()          // 扫描题目
ZHS.run()           // 开始
ZHS.dry(true)       // 开/关干跑
ZHS.seen()          // 看接口缓存到的题目
ZHS.requests()      // 看所有拦截到的请求
ZHS.load({ "题干归一化文本": "A" })   // 手动塞题库

// AI
ZHS.aiOn('sk-xxx')                       // 一行开 AI
ZHS.aiProbe('国家安全的核心是什么', ['人民安全','政治安全','经济安全','军事安全'])
ZHS.aiCost()                             // 调用/缓存/失败次数
ZHS.aiCacheSize()                        // 缓存了多少题
ZHS.aiCacheClear()                       // 清缓存
```

`ZHS.aiProbe()` 是最有用的排查命令——单独拿一道题问 AI，看它返回什么、解析成什么，不点页面。

---

## 2. 小米 HyperOS 4 版

### 能做的方案对比

| 方案 | 要什么 | 稳定性 | 适合 |
|---|---|---|---|
| **AutoX.js 无障碍**（本仓库） | 装 APK + 开权限 | ★★★★ | 手机原生答题，推荐 |
| Shizuku + uiautomator2 | 电脑 + USB/WiFi 调试 | ★★★★★ | 电脑在旁边时最稳 |
| 投屏 scrcpy + PC 脚本 | 电脑 + 数据线 | ★★★★ | 想复用浏览器版逻辑 |
| 超级小爱自动化 | 只支持预设流程 | ★★ | 做不到读屏判断题目 |

HyperOS 4 的「超级小爱」能跨应用点按钮，但**它读不懂题目内容**，答题这种需要"看题→查答案→选对应项"的活它干不了。真正能自动化的是 **AutoX.js**。

### HyperOS 4 必开的设置（少一个都跑不起来）

按顺序来，**这些是 HyperOS 特有的坑**：

1. **装 AutoX.js**
   官网/GitHub 下 `AutoX.js` APK 安装。装完先别开。

2. **无障碍服务**
   `设置 → 更多设置 → 无障碍 → 已下载的应用 → AutoX.js → 开启`
   - HyperOS 4 可能会弹「此应用属于受限设置」→ 点**允许受限设置**（安卓 13+ 的新限制，HyperOS 上尤其严格）

3. **电池**
   `设置 → 应用设置 → 应用管理 → AutoX.js → 省电策略 → 无限制`
   （默认"智能省电"会在 3 分钟后杀脚本）

4. **自启动**
   `应用管理 → AutoX.js → 自启动 → 允许`

5. **后台弹出界面**（悬浮窗）
   `应用管理 → AutoX.js → 其他权限 → 显示悬浮窗 → 允许`

6. **关闭 MIUI/HyperOS 优化**（关键，很多脚本在 HyperOS 上点不动就是这个）
   `设置 → 我的设备 → 全部参数 → 连点 MIUI 版本 7 次` 开开发者模式
   → `更多设置 → 开发者选项 → 启用 MIUI 优化 → 关闭`
   重启手机。

7. **智慧树 App 也要放行**
   `应用管理 → 智慧树 → 省电策略 → 无限制`

### 用法

1. 改 `hyperos4/autox-zhihuishu.js` 顶上的配置：
   ```js
   // 题库（有就跑，没有也行）
   BANK_URL: "http://192.168.1.100:8899/query",   // ← 你电脑的 IP
   ADD_URL:  "http://192.168.1.100:8899/add",

   // AI 实时解题（推荐，题库没命中就现算）
   AI: {
       ENABLED: true,
       URL: "https://api.deepseek.com/chat/completions",
       KEY: "sk-你的key",
       MODEL: "deepseek-chat",
       VIA_PROXY: false,        // true = 走电脑的 /ai，手机不用存 key
   },
   ```
2. 把文件放到手机 `/sdcard/脚本/`
3. AutoX.js 里打开运行 → 出现悬浮窗
4. 打开智慧树 App 进入习题页 → 点 **「仅扫描」** 确认识别 → 关掉 `DRY_RUN` → 点 **「开始答题」**

**手机端两种 AI 接法，选一个：**

| 方式 | 手机要不要存 key | 说明 |
|---|---|---|
| `VIA_PROXY: false` | 要 | 手机直连 AI，AutoX 的 HTTP 无 CORS 限制，最省事 |
| `VIA_PROXY: true` | 不要 | 走电脑 `bank-server` 的 `/ai`，key 只在电脑上 |

### 它是怎么工作的

不猜死 UI，而是遍历无障碍树拿文本：

```
遍历所有文本节点 → 识别 "A. xxx" 样式的选项 → 按 Y 坐标聚成一组
   → 在选项上方找最长文本当题干 → 判断题干里的"单选/多选/判断"
   → 查题库 → 没命中就调 AI 现算 → 拿到 "A" → 点对应选项 → 找"下一题"继续
```

智慧树 App 内是 WebView，无障碍能读到里面的文本，所以这条路通。

### 手机连不上电脑？

1. 确认同一个 WiFi
2. 电脑防火墙放行 8899 端口：
   ```powershell
   New-NetFirewallRule -DisplayName "zhs-bank" -Direction Inbound -LocalPort 8899 -Protocol TCP -Action Allow
   ```
3. 手机浏览器先访问 `http://<IP>:8899/stats` 能出 JSON 就通了

---

## 3. 本地题库服务

```bash
pip install flask      # 其实只用标准库, flask 可以不装
python hyperos4/bank-server.py --port 8899
```

启动后会打印本机 IP。题库存在 `bank.json`。

### 题库格式

```json
{
  "国家安全的内涵包括哪些方面": "ABC",
  "总体国家安全观的核心要义是什么": "A",
  "判断：国家安全只包括军事安全": "F",
  "填空题示例": "答案1|答案2"
}
```

- 单选 `"A"`，多选 `"ABC"`，判断 `"T"`/`"F"`，填空多空用 `|` 分隔
- 键是**归一化后的题干**（去标点、去题号、转小写），服务端会自动再归一化一次，所以直接写原题也行

### 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/query` | `{key, stem, type, options}` → `{answer}` |
| POST | `/add` | `{key, answer}` 收录新题 |
| POST | `/import` | 批量导入 `{题干: 答案}` |
| GET | `/stats` | 题库条数 / 命中数 |

### 怎么攒题库

第一次跑的时候大部分题会「未命中」。两种攒法：

1. **手动补**：把控制台/日志里未命中的题干，加进 `bank.json`
2. **考后回收**（更高效）：智慧树很多题在**提交后**会显示正确答案。这时打开 F12 看 `getUserAnswers` / `exam/getUserAnswers` 的响应，里面有正确答案，抄进题库

攒够一两轮，命中率就上来了。

---

## 4. 目录结构

```
zhihuishu-auto/
├── zhihuishu-auto.user.js        # 浏览器用户脚本 (三通道: 接口 + DOM + AI)
├── test-logic.js                 # 逻辑回归测试 (node test-logic.js → 63/63)
├── README.md                     # 本文件
├── hyperos4/
│   ├── autox-zhihuishu.js        # HyperOS 4 / 安卓 无障碍脚本 (题库 + AI)
│   ├── bank-server.py            # 本地题库服务 + AI 代理
│   └── bank.json                 # 题库 (首次运行自动建)
└── bundles/
    ├── exam.js                   # 从智慧树抓的前端 bundle (接口来源)
    └── study.js
```

---

## 5. 排查

| 现象 | 原因 | 处理 |
|---|---|---|
| 面板不出现 | 油猴没启用 / URL 不匹配 | 确认 `@match` 覆盖当前域名，刷新页面 |
| 扫到 0 题 | 题目在弹窗里还没打开 | 点「点开入口」，或手动打开测验再扫描 |
| 扫到题但选错 | 选项文本被去掉前缀了 | 看控制台 `ZHS.scan()` 输出，题干预览对不上就反馈 |
| 点了没反应 | Vue 受控组件 | 脚本已带 `input.checked + change` 兜底；仍不行就手动点一次 |
| HyperOS 上点不动 | MIUI 优化没关 / 无障碍受限 | 回到第 2 节第 6 步 |
| 手机连不上题库 | 防火墙 / 不同网段 | `http://<IP>:8899/stats` 自测 |

---

## 6. 已实测到的真实信息

在 `wisdom-mooc.zhihuishu.com` + 「国家安全教育」课程（山东大学）环境下实测：

- 页面框架：**Vue 3 + Element Plus**（`data-v-*` 属性，`.el-collapse-item` / `.el-dialog`）
- 章节测试入口：`.test-box`（每章一个，共 21 个）
- 点击「测试」会依次触发：`queryIsLimitFlow`（返回 `isOpen:false`）→ `findExamCorrectType`（返回 `data:"0"`）
- 题目弹窗容器是 Element Plus 的 `.el-dialog` / `.el-overlay`
- 页面里有腾讯验证码 `tcaptcha_iframe_dy`

这些数据结构已经写进脚本的 `Q_SEL` / `O_SEL` 常量里。

---

## 7. 验证情况（哪些测过，哪些没测）

### 7.1 逻辑层

| 项目 | 结果 |
|---|---|
| `node --check zhihuishu-auto.user.js` | 通过 |
| `python -m py_compile bank-server.py` | 通过 |
| `node test-logic.js` | **63/63 通过** |
| 题库服务 `/add` → `/query` 精确命中 | 通过 |
| 归一化跨标点命中（"1. 国家安全的核心，是什么？" → 命中"国家安全的核心是什么"） | 通过 |
| 未收录题返回 `answer:null` 而非乱猜 | 通过 |
| `/ai` 无 key 时返回结构化错误（不崩溃） | 通过 |

### 7.2 真实浏览器实测（Edge 157 + 已登录账号）

用 CDP 把脚本注入 `wisdom-mooc.zhihuishu.com` 的真页面（山东大学「国家安全教育」），实测结果：

| 项目 | 结果 |
|---|---|
| 脚本注入并执行（base64 + TextDecoder 还原 UTF-8） | 成功，面板挂载，`window.ZHS` 可用 |
| 页面结构识别 | 21 个章节、21 个 `.test-box`、7 个 Element Plus 弹窗容器 |
| 拦截智慧树接口 | hook 正常工作，抓到 `queryIsLimitFlow` / `findExamCorrectType` |
| 点开章节测试 | **打不开**，见下方说明 |
| 端到端识别 + 作答（Element Plus 结构夹具） | 识别 3 题全对，作答 Q1=A / Q2=ABC / Q3=B 全对 |
| 连续 run 两次 | 两次均 ✅3 ❌0，无退化 |
| AI 无 key 降级 | 不发起请求、不崩溃、题目标记未命中 |

**关于"点不开章节测试"**：我试了两种方式——页面内 JS 派发完整事件序列（pointerdown/mousedown/pointerup/mouseup/click），以及真实 CDP 鼠标点击（`click ok at=(126.4, 412.4)`，确认点到了元素）。两种都只触发 `queryIsLimitFlow`（返回 `isOpen:false`）和 `findExamCorrectType`（返回 `data:"0"`），**`popupAnswer/lessonPopupExam`（真正取题的接口）从未被调用**，弹窗也不渲染。

结论：不是脚本点不到，是**业务层拦住了**（最可能是该章视频进度未达标，或需要从课程后台的"测验"列表进入）。脚本本身在真页面上功能正常。

### 7.3 实测中发现并修复的 2 个真实 bug

**Bug 1 · 英文长单词被截出假答案**

模型返回 `The answer is D` 时，原实现 `match(/[A-H]{1,8}/)` 从 `THE` 里截出了 **`HE`** → 答案错到离谱。
修复：按非字母切 token，只取全为 A–H 的独立词。

**Bug 2 · 标记污染题干，第二次 run 全部失配**

`mark()` 会把 `[已答 A · 题库]` 追加进题干 DOM，导致第二次扫描出来的题干变了、题库 key 对不上——**点两次"开始"就全题未命中**。
实测现象：第一次 ✅3，第二次 ❌3。
修复：标记加 `zhs-mark` class，`stemText()` 取文本时剔除；`mark()` 每次先清旧标记。
回归验证：修复后连跑两次都是 ✅3 ❌0。

### 7.4 仍然没测到的

1. **真实题目弹窗的 DOM** —— 因为进不去测验，`Q_SEL` / `OPT_SEL` 只在 Element Plus 夹具上验证过，没被智慧树的真实题目验证。**第一次用务必先点「扫描」。**
2. **AI 真实调用** —— 没有你的 key，只验证了"无 key 时优雅降级"。填 key 后建议先跑 `ZHS.aiProbe()` 单题试算。
3. **HyperOS 4 实机** —— AutoX.js 脚本按标准无障碍 API 写的，MIUI/HyperOS 的实际点按行为没在真机上验证。
4. **正式安装路径** —— 实测用的是 CDP 临时注入，刷新即失效。日常使用请按第 1 节装 Tampermonkey。
