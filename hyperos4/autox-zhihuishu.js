// ============================================================================
// 智慧树自动答题 · 小米 HyperOS 4 / 安卓 无障碍版 (AutoX.js)
// ----------------------------------------------------------------------------
// 适用: AutoX.js 6.x+ (开源, 无 root, 走 Android AccessibilityService)
// 用法: 1) 手机装 AutoX.js → 授予无障碍/悬浮窗/后台运行
//       2) 把本文件放 /sdcard/脚本/ 下, 在 AutoX.js 里运行
//       3) 先改下面 CFG.BANK_URL 为你电脑上 bank-server.py 的地址
//       4) 打开智慧树 App 的习题页 → 点悬浮窗「开始」
//
// 设计: 不猜死 UI, 而是遍历无障碍树取文本 → 聚成"题干+选项" → 查题库 → 点选项
//       智慧树 App 内是 WebView(H5), 无障碍能读到里面的文本节点。
// ============================================================================

"ui";
// ↑ 保留 ui 模式以支持悬浮窗; 若你的 AutoX 版本报错, 删掉这一行即可

// ───────────────────────────── 配置 ─────────────────────────────
var CFG = {
    BANK_URL: "http://192.168.1.100:8899/query",  // ← 改成你 PC 的局域网 IP
    ADD_URL:  "http://192.168.1.100:8899/add",    // 可选: 自动收集新题
    DRY_RUN: true,          // true = 只高亮不点击, 先跑一遍确认识别正确
    DELAY: 900,             // 每次点击间隔 ms
    LOOP: true,             // 自动点"下一题"
    SCAN_ONLY: false,       // 只扫描并把题目结构打印出来
    SELF_ANSWER: false,     // 查不到答案时随机猜(有风险, 默认关)

    // ── AI 实时解题 (手机直连 AI 接口, 无 CORS 限制) ──
    AI: {
        ENABLED: false,
        URL: "https://api.deepseek.com/chat/completions",
        KEY: "",                       // ← 填你的 key
        MODEL: "deepseek-chat",
        VIA_PROXY: false,              // true = 走电脑上 bank-server 的 /ai (key 留在电脑)
        PROXY_URL: "http://192.168.1.100:8899/ai",
    },
};

// ───────────────────────────── 悬浮窗 ─────────────────────────────
var win = floaty.rawWindow(
    <frame gravity="top|end" margin="12">
        <vertical bg="#ffffffff" padding="8" w="200">
            <text id="title" text="智慧树答题" textSize="14sp" textStyle="bold" textColor="#0ea5e9"/>
            <text id="stat" text="就绪" textSize="11sp" textColor="#374151"/>
            <button id="go" text="开始答题" textSize="12sp" style="Widget.AppCompat.Button.Colored"/>
            <button id="scan" text="仅扫描" textSize="12sp"/>
            <button id="close" text="关闭" textSize="12sp"/>
        </vertical>
    </frame>
);
win.setPosition(20, 200);
win.setTouchable(true);

var running = false;

win.go.click(function () {
    if (running) { toast("正在运行中"); return; }
    running = true;
    threads.start(function () {
        try { mainLoop(); } catch (e) { toast("出错: " + e); log(e); }
        running = false;
    });
});

win.scan.click(function () {
    threads.start(function () {
        var qs = collectQuestions();
        ui.run(function () { win.stat.setText("扫到 " + qs.length + " 题"); });
        qs.forEach(function (q, i) {
            log("──── 第" + (i + 1) + "题 [" + q.type + "] ────");
            log("题干: " + q.stem);
            q.options.forEach(function (o) { log("  " + o.letter + ". " + o.text); });
        });
        toast("扫到 " + qs.length + " 题, 详见日志");
    });
});

win.close.click(function () { win.close(); exit(); });

// ───────────────────────── 无障碍: 采集文本节点 ─────────────────────────
function collectTexts() {
    var out = [];
    var root = auto.root;
    if (!root) return out;

    function walk(n, d) {
        if (!n || d > 40) return;
        try {
            var t = n.text();
            if (t && t.trim().length > 0) {
                var b = n.bounds();
                if (b.width() > 0 && b.height() > 0) {
                    out.push({
                        text: t.trim(),
                        x: b.centerX(),
                        y: b.centerY(),
                        w: b.width(),
                        h: b.height(),
                        clickable: n.clickable(),
                        cls: (n.className() || "").toString(),
                        node: n,
                    });
                }
            }
            for (var i = 0; i < n.childCount(); i++) walk(n.child(i), d + 1);
        } catch (e) {}
    }
    walk(root, 0);
    return out;
}

// ───────────────────────── 把文本聚成题目 ─────────────────────────
var OPT_RE = /^\s*[（(]?\s*([A-Ha-h])\s*[)）]?\s*[.、)．:：]?\s*(.+)$/;
var STEM_HINT = /(单选题|多选题|判断题|填空题)/;

function collectQuestions() {
    var nodes = collectTexts();
    if (!nodes.length) return [];

    // 1) 找所有"选项样式"的节点
    var optNodes = [];
    nodes.forEach(function (n) {
        var m = n.text.match(OPT_RE);
        if (m && n.text.length <= 200 && m[2] && m[2].trim().length > 0) {
            optNodes.push({ letter: m[1].toUpperCase(), text: m[2].trim(), x: n.x, y: n.y, node: n.node });
        }
    });

    // 2) 选项按 y 聚类成"一组选项"
    optNodes.sort(function (a, b) { return a.y - b.y; });
    var groups = [];
    var cur = [];
    var lastY = -9999;
    optNodes.forEach(function (o) {
        if (o.y - lastY > 300 && cur.length) { groups.push(cur); cur = []; }
        cur.push(o);
        lastY = o.y;
    });
    if (cur.length) groups.push(cur);

    // 3) 每组选项向上找题干
    var questions = [];
    groups.forEach(function (g) {
        if (g.length < 2) return;
        var firstY = g[0].y;
        var cands = nodes.filter(function (n) {
            return n.y < firstY - 5 && firstY - n.y < 900 && n.text.length > 4 && !OPT_RE.test(n.text);
        });
        cands.sort(function (a, b) { return b.y - a.y; });

        var stem = "";
        if (cands.length) {
            stem = cands[0].text;
            // 题干常被拆成多行, 往上拼
            for (var i = 1; i < cands.length && stem.length < 30; i++) stem = cands[i].text + " " + stem;
        }
        if (!stem) return;

        var type = "single";
        if (/多选/.test(stem)) type = "multi";
        else if (/判断/.test(stem) || /^(正确|错误|对|错|√|×)$/.test(g[0].text)) type = "judge";
        else if (/填空/.test(stem) || !g.length) type = "blank";

        questions.push({ stem: stem.replace(/[(（]\s*(单选|多选|判断|填空)[题]?\s*[)）]/g, "").trim(), type: type, options: g });
    });

    return questions;
}

// ───────────────────────── 归一化 + 查题库 ─────────────────────────
function normQ(s) {
    return String(s || "")
        .replace(/^\s*\d+[.、)]\s*/, "")
        .replace(/[（(]\s*[）)]/g, "")
        .replace(/[\s\u00a0，,。.、；;：:！!？?"'“”‘’（）()【】\[\]<>·—\-_+=/*@#￥$%^&|\\~`]/g, "")
        .toLowerCase();
}

// ───────────────────────── 查题库 ─────────────────────────
function queryBankOnly(q) {
    if (!CFG.BANK_URL || CFG.BANK_URL.indexOf("192.168.1.100") >= 0) return null;
    try {
        var r = http.postJson(CFG.BANK_URL, {
            key: normQ(q.stem),
            stem: q.stem,
            type: q.type,
            options: q.options.map(function (o) { return o.text; }),
        }, { timeout: 5000 });
        if (r && r.statusCode === 200 && r.body && r.body.json) {
            var j = r.body.json();
            if (j && j.answer) return String(j.answer);
        }
    } catch (e) { log("题库请求失败: " + e); }
    return null;
}

// ───────────────────────── AI 实时解题 ─────────────────────────
function buildAiPrompt(q) {
    var opts = q.options.map(function (o) { return o.letter + ". " + o.text; }).join("\n");
    var rule;
    if (q.type === "multi") rule = "这是多选题。输出所有正确选项的字母, 连写, 不要空格逗号(例如 ABC)。";
    else if (q.type === "judge") rule = "这是判断题。题干说法正确输出 A, 错误输出 B。";
    else rule = "这是单选题。输出唯一正确选项的字母(例如 A)。";

    return "你在解答一道大学课程的题目。\n\n题目: " + q.stem +
        "\n\n选项:\n" + opts + "\n\n" + rule +
        "\n\n严格要求: 只输出答案字母, 不要任何解释、标点、空格或多余文字。无法确定时只输出 UNKNOWN。";
}

function parseAiAnswer(text) {
    var raw = String(text || "").trim();
    if (!raw) return "";
    if (/UNKNOWN|无法确定|不确定|无法判断/i.test(raw)) return "";

    // 1) 取独立字母 token, 避免从 THE/ANSWER 单词里截出假答案
    var cleaned = raw.replace(/答案|选项|应选|选择/gi, " ");
    var tokens = cleaned.toUpperCase().split(/[^A-Z]+/).filter(Boolean);
    var letters = tokens.filter(function (t) { return /^[A-H]{1,8}$/.test(t); });
    if (letters.length) return letters[letters.length - 1];

    // 2) 判断题: 模型可能直接回"正确/错误/对/错"
    if (/不正确|不对|错误|×|^错/.test(raw)) return "F";
    if (/正确|√|^对|^是/.test(raw)) return "T";

    return "";
}

function aiAnswer(q) {
    var ai = CFG.AI;
    if (!ai.ENABLED) return null;
    if (!ai.VIA_PROXY && !ai.KEY) { log("AI 已开但没填 KEY"); return null; }

    var url = ai.VIA_PROXY ? ai.PROXY_URL : ai.URL;
    var headers = { "Content-Type": "application/json" };
    if (!ai.VIA_PROXY) headers["Authorization"] = "Bearer " + ai.KEY;

    var body = {
        model: ai.MODEL,
        messages: [
            { role: "system", content: "你是答题引擎, 只输出答案字母, 从不解释。" },
            { role: "user", content: buildAiPrompt(q) },
        ],
        temperature: 0,
        max_tokens: 32,
        stream: false,
    };

    try {
        var r = http.postJson(url, body, { headers: headers, timeout: 30000 });
        if (!r || r.statusCode !== 200) {
            log("AI HTTP " + (r ? r.statusCode : "null") + " " + (r ? String(r.body.string()).slice(0, 120) : ""));
            return null;
        }
        var j = r.body.json();
        if (!j || j.error) {
            log("AI 报错: " + (j && j.error ? j.error.message : "unknown"));
            return null;
        }
        var content = (j.choices && j.choices.length) ? j.choices[0].message.content : "";
        var a = parseAiAnswer(content);
        if (a) { log("AI -> " + a + " | " + q.stem.slice(0, 26)); return a; }
        log("AI 未给出可用答案: " + String(content).slice(0, 40));
    } catch (e) {
        log("AI 请求失败: " + e);
    }
    return null;
}

// 统一入口: 先题库, 再 AI
function queryBank(q) {
    var a = queryBankOnly(q);
    if (a) return a;
    return aiAnswer(q);
}

// ───────────────────────── 点选项 ─────────────────────────
function tapOption(opt) {
    if (CFG.DRY_RUN) {
        toast("将选 " + opt.letter + " (干跑模式)");
        return false;
    }
    // 优先用无障碍 click, 失败再坐标点击
    var ok = false;
    try { if (opt.node) ok = opt.node.click(); } catch (e) {}
    if (!ok) { click(opt.x, opt.y); }
    sleep(CFG.DELAY);
    return true;
}

function tapNext() {
    var nextRe = /^\s*(下一题|下一页|继续|下一部分)\s*$/;
    var nodes = collectTexts();
    for (var i = 0; i < nodes.length; i++) {
        if (nextRe.test(nodes[i].text)) {
            try { if (nodes[i].node.click()) { sleep(CFG.DELAY); return true; } } catch (e) {}
            click(nodes[i].x, nodes[i].y);
            sleep(CFG.DELAY);
            return true;
        }
    }
    return false;
}

// ───────────────────────── 主流程 ─────────────────────────
function mainLoop() {
    var round = 0;
    while (CFG.LOOP && round < 200) {
        round++;
        var qs = collectQuestions();
        if (!qs.length) {
            ui.run(function () { win.stat.setText("没找到题目, 请手动进入习题页"); });
            log("第" + round + "轮: 没找到题目");
            sleep(1500);
            if (round > 3) break;
            continue;
        }

        var done = 0, miss = 0;
        for (var i = 0; i < qs.length; i++) {
            var q = qs[i];
            var ans = queryBank(q);
            ui.run(function () {
                win.stat.setText("第" + round + "轮 " + (i + 1) + "/" + qs.length + " | " + (ans ? "答:" + ans : "未命中"));
            });

            if (!ans) { miss++; log("未命中: " + q.stem.slice(0, 40)); continue; }

            var want = resolveLetters(q, ans);
            if (!want.length) { miss++; continue; }

            q.options.forEach(function (o) {
                if (want.indexOf(o.letter) >= 0) { tapOption(o); done++; }
            });
            sleep(CFG.DELAY);
        }

        log("第" + round + "轮完成: 作答 " + done + ", 未命中 " + miss);
        ui.run(function () { win.stat.setText("第" + round + "轮: 答 " + done + " / 缺 " + miss); });

        if (CFG.DRY_RUN) { toast("干跑结束, 关掉 DRY_RUN 再跑"); break; }
        if (!tapNext()) {
            log("没有下一题按钮, 结束");
            break;
        }
    }
    toast("流程结束");
}

function resolveLetters(q, ans) {
    var a = String(ans).trim();
    if (q.type === "judge") {
        var up = a.toUpperCase();
        var wantTrue = ["T", "TRUE", "正确", "对", "√", "A", "是", "Y"].indexOf(up) >= 0;
        var wantFalse = ["F", "FALSE", "错误", "错", "×", "B", "否", "N"].indexOf(up) >= 0;
        if (!wantTrue && !wantFalse) return [];
        var out = [];
        q.options.forEach(function (o) {
            var t = o.text.trim();
            var isT = /^(正确|对|√|是|true)$/i.test(t);
            var isF = /^(错误|错|×|否|false)$/i.test(t);
            if (wantTrue && isT) out.push(o.letter);
            if (wantFalse && isF) out.push(o.letter);
        });
        return out;
    }
    var letters = a.replace(/[^A-Ha-h]/g, "").toUpperCase().split("");
    return letters;
}

// ───────────────────────── 启动 ─────────────────────────
auto.waitFor();   // 等无障碍服务就绪
toast("智慧树答题脚本已就绪");
log("BANK_URL = " + CFG.BANK_URL + " | DRY_RUN = " + CFG.DRY_RUN);
setInterval(function () {}, 1000);   // 保活
