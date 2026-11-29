// ==UserScript==
// @name         智慧树自动答题助手 v2 (双通道: 接口拦截 + DOM)
// @namespace    local.zhihuishu.auto
// @version      2.0.0
// @description  智慧树随堂练习/章节测试/作业自动答题。通道A拦截 popupAnswer 接口直接取题取答案；通道B解析 DOM 题库匹配。默认干跑。
// @match        *://*.zhihuishu.com/*
// @match        *://*.zhihuishu.cn/*
// @match        *://*.hike.com/*
// @run-at       document-start
// @grant        GM_xmlhttpRequest
// @grant        unsafeWindow
// @connect      *
// ==/UserScript==

(function () {
  'use strict';
  const W = (typeof unsafeWindow !== 'undefined') ? unsafeWindow : window;

  // ══════════════════════════════ 配置 ══════════════════════════════
  const CFG = {
    dryRun: true,          // 干跑：只标注不点击
    autoSubmit: false,     // 每题答完自动点"提交/保存"
    autoNext: true,        // 多题分页时自动翻页
    answerDelay: 900,      // 每步间隔 ms（别调太小，智慧树有 cheat 埋点）
    clickSettle: 220,
    bankUrl: '',           // 本地题库服务 http://<PC_IP>:8899/query
    bank: {},              // { 归一化题干: "A" | "AB" | "T"/"F" | "填空答案" }
    fuzzyLen: 24,
    apiMode: true,         // 开启接口拦截通道
    apiHosts: /(studyservice-api|studentexam-api|aistudy)\.zhihuishu\.com/,
    apiPaths: /(popupAnswer|lessonPopupExam|exam\/|getUserAnswers|aitraining|findExamCorrectType|isCheckAnswer)/i,

    // ── AI 实时解题（OpenAI 兼容接口；DeepSeek / 豆包 / 通义 / Moonshot 通用）──
    ai: {
      enabled: false,                 // 打开后：题库没命中时由 AI 现算
      baseUrl: 'https://api.deepseek.com/chat/completions',
      apiKey: '',                     // ← 填你的 key
      model: 'deepseek-chat',
      viaProxy: false,                // 浏览器直连被 CORS 挡时，改走 bank-server 的 /ai
      proxyUrl: 'http://127.0.0.1:8899/ai',
      timeoutMs: 20000,
      retries: 1,
      cache: true,                    // 同题不重复问，省钱
    },
  };

  // ══════════════════════════ 智慧树真实接口（从 bundle 提取）══════════════════════════
  // 来源: wisdom-mooc.zhihuishu.com/assets/study-*.js 与 exam-*.js
  const API = {
    lessonPopupExam: '//studyservice-api.zhihuishu.com/gateway/t/v1/popupAnswer/lessonPopupExam',
    savePopupAnswer: '//studyservice-api.zhihuishu.com/gateway/t/v1/popupAnswer/batchSaveLessonPopupExamSaveAnswer',
    loadVideoPointer: '//studyservice-api.zhihuishu.com/gateway/t/v1/popupAnswer/loadVideoPointerInfo',
    isCheckAnswer: '//studyservice-api.zhihuishu.com/gateway/t/v1/isCheckAnswer',
    findExamCorrectType: '//studyservice-api.zhihuishu.com/gateway/t/v1/findExamCorrectType',
    examStart: 'https://aistudy.zhihuishu.com/gateway/t/v1/exam/start',
    examSubmit: 'https://aistudy.zhihuishu.com/gateway/t/v1/exam/submit',
    getUserAnswers: 'https://aistudy.zhihuishu.com/gateway/t/v1/exam/getUserAnswers',
    aiTrainingPaper: 'https://aistudy.zhihuishu.com/gateway/t/v1/aitraining/exampaperByQuery',
    aiTrainingSubmit: 'https://aistudy.zhihuishu.com/gateway/t/v1/aitraining/examsubmit',
    queryIsLimitFlow: '//studentexam-api.zhihuishu.com/studentExam/gateway/t/v1/app/queryIsLimitFlow',
  };

  // ══════════════════════════ 文本归一化 ══════════════════════════
  const PUNCT = /[\s\u00a0，,。.、；;：:！!？?"'“”‘’（）()【】\[\]〈〉《》<>·—\-_+=/*@#￥$%^&|\\~`]/g;
  const norm = (s) => String(s || '')
    .replace(/^\s*(?:\d+[.、)]|第\s*\d+\s*题)\s*/, '')
    .replace(/[（(]\s*[）)]/g, '')
    .replace(PUNCT, '').toLowerCase();

  function hash(s) {
    let h = 0x811c9dc5;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = (h + ((h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24))) >>> 0; }
    return 'q' + h.toString(36);
  }

  const visible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0';
  };

  // ═══════════════════ 通道 A：接口拦截（document-start 即挂载）═══════════════════
  const API_LOG = [];
  const SEEN_Q = new Map();     // 从接口拿到的题目: key -> {stem,type,options,answer}

  function interesting(url) {
    return CFG.apiHosts.test(url) && CFG.apiPaths.test(url);
  }

  /** 从任意 JSON 里递归挖出"题目对象" */
  function harvestQuestions(obj, depth = 0) {
    if (!obj || depth > 8) return;
    if (Array.isArray(obj)) { obj.forEach((o) => harvestQuestions(o, depth + 1)); return; }
    if (typeof obj !== 'object') return;

    // 题干字段的各种可能命名
    const stemKeys = ['questionName', 'questionContent', 'stem', 'content', 'name', 'title', 'questionTitle', 'topicName'];
    const stem = stemKeys.map((k) => obj[k]).find((v) => typeof v === 'string' && v.trim().length > 3);

    if (stem) {
      // 选项：数组 / JSON 字符串
      let opts = obj.questionOptions || obj.options || obj.optionList || obj.answers || obj.choices;
      if (typeof opts === 'string') { try { opts = JSON.parse(opts); } catch (e) { opts = null; } }
      const optTexts = Array.isArray(opts)
        ? opts.map((o) => (typeof o === 'string' ? o : o.content || o.optionContent || o.name || '')).filter(Boolean)
        : [];

      // 答案候选字段
      const ansKeys = ['correctAnswer', 'answer', 'rightAnswer', 'correctOption', 'standardAnswer', 'rightKey', 'answerKey'];
      let ans = ansKeys.map((k) => obj[k]).find((v) => v != null && String(v).trim() !== '' && String(v) !== '0');
      if (Array.isArray(ans)) ans = ans.join('');
      if (ans && typeof ans === 'object') ans = ans.content || ans.answer || '';

      if (optTexts.length || ans) {
        const k = norm(stem);
        const prev = SEEN_Q.get(k) || {};
        SEEN_Q.set(k, {
          stem: stem.trim(), key: k, type: detectTypeFromObj(obj, stem, optTexts),
          options: optTexts.length ? optTexts : prev.options || [],
          answer: ans != null ? String(ans) : prev.answer || '',
          src: 'api',
        });
      }
    }
    for (const k in obj) {
      const v = obj[k];
      if (v && typeof v === 'object') harvestQuestions(v, depth + 1);
    }
  }

  function detectTypeFromObj(o, stem, opts) {
    const t = String(o.questionType || o.type || o.questionTypeId || o.typeName || '') + ' ' + stem;
    if (/多选|multi|checkbox/i.test(t)) return 'multi';
    if (/判断|judge|true_?false/i.test(t)) return 'judge';
    if (/填空|blank|fill/i.test(t)) return 'blank';
    if (opts.length === 2 && opts.every((x) => /^(正确|错误|对|错|√|×|是|否)$/.test(x.trim()))) return 'judge';
    return 'single';
  }

  function hookNetwork() {
    try {
      const XO = W.XMLHttpRequest.prototype.open;
      const XS = W.XMLHttpRequest.prototype.send;
      W.XMLHttpRequest.prototype.open = function (m, u) { this.__u = String(u || ''); this.__m = m; return XO.apply(this, arguments); };
      W.XMLHttpRequest.prototype.send = function (b) {
        this.__b = b;
        this.addEventListener('load', () => {
          try {
            const u = this.__u || '';
            if (!interesting(u)) return;
            const text = this.responseText || '';
            API_LOG.push({ m: this.__m, u, req: String(this.__b || '').slice(0, 2000), res: text.slice(0, 200000), t: Date.now() });
            try { harvestQuestions(JSON.parse(text)); } catch (e) {}
            updateStat();
          } catch (e) {}
        });
        return XS.apply(this, arguments);
      };

      const F = W.fetch;
      if (F) {
        W.fetch = async function (...a) {
          const url = typeof a[0] === 'string' ? a[0] : (a[0] && a[0].url) || '';
          const init = a[1] || {};
          const r = await F.apply(this, a);
          try {
            if (interesting(url)) {
              const c = r.clone();
              c.text().then((text) => {
                API_LOG.push({ m: init.method || 'GET', u: url, req: String(init.body || '').slice(0, 2000), res: text.slice(0, 200000), t: Date.now() });
                try { harvestQuestions(JSON.parse(text)); } catch (e) {}
                updateStat();
              }).catch(() => {});
            }
          } catch (e) {}
          return r;
        };
      }
    } catch (e) { console.warn('[ZHS] hook failed', e); }
  }
  if (CFG.apiMode) hookNetwork();

  // ══════════════════════════ 通道 B：DOM 解析 ══════════════════════════
  const Q_SEL = [
    '.el-dialog .question-item', '.el-dialog [class*="question-item"]', '.el-dialog [class*="questionItem"]',
    '.el-drawer [class*="question-item"]',
    '.question-item', '.questionItem', '.subject-item', '.exam-question', '.topic-item', 'li.question',
    '[class*="question-item"]', '[class*="questionItem"]', '[class*="subject-item"]', '[class*="topic-item"]',
  ];
  const STEM_SEL = [
    '.question-content', '.questionContent', '.subject', '.stem', '.topic-title',
    '.question-title', '.questionTitle', '.question-stem', '[class*="stem"]',
  ];
  const OPT_SEL = [
    '.option-item', '.optionItem', '.answer-item', '.answerItem', 'li.option',
    '.option', '.answer', '.choice', '.el-radio', '.el-checkbox',
    '[class*="option-item"]', '[class*="choice-item"]', '[class*="answer-item"]',
  ];

  const pick = (root, list) => {
    for (const s of list) {
      const f = [...root.querySelectorAll(s)].filter((e) => e !== root && visible(e) && (e.innerText || '').trim());
      if (f.length) return f;
    }
    return [];
  };

  function scanDom() {
    let blocks = [];
    for (const sel of Q_SEL) {
      const f = [...document.querySelectorAll(sel)].filter((e) => visible(e) && e.innerText.trim().length > 4);
      if (f.length > blocks.length) blocks = f;
      if (blocks.length) break;
    }
    if (!blocks.length) {
      const marks = [...document.querySelectorAll('*')].filter(
        (e) => e.children.length === 0 && /^\s*[(（]?\s*(单选|多选|判断|填空)题?\s*[)）]?\s*$/.test(e.textContent || '')
      );
      blocks = marks.map((m) => {
        let p = m;
        for (let i = 0; i < 6 && p.parentElement; i++) {
          p = p.parentElement;
          if (p.querySelectorAll('li,[class*="option"],.el-radio,.el-checkbox').length >= 2) return p;
        }
        return m.parentElement || m;
      });
    }
    blocks = [...new Set(blocks)].filter((b) => !blocks.some((o) => o !== b && o.contains(b)));

    return blocks.map((box, i) => {
      const stemEls = pick(box, STEM_SEL);
      let stem = (stemEls[0] ? stemText(stemEls[0]) : stemText(box)).trim();
      stem = (stem.split('\n').filter((l) => !/^[A-H][.、)．:：\s]/.test(l.trim()))[0] || stem)
        .replace(/[(（]\s*(单选|多选|判断|填空)[题]?\s*[)）]/g, '').trim();

      const opts = pick(box, OPT_SEL).filter((o, _, arr) => !arr.some((x) => x !== o && x.contains(o)));
      const key = norm(stem);
      const fromApi = SEEN_Q.get(key);
      return {
        index: i, el: box, stem, key, h: hash(key),
        type: fromApi?.type || detectType(stem, opts, box),
        apiAnswer: fromApi?.answer || '',
        apiOptions: fromApi?.options || [],
        options: opts.map((o, j) => ({
          el: o, letter: String.fromCharCode(65 + j),
          label: (o.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 140),
          selected: isSelected(o),
        })),
      };
    }).filter((q) => q.stem.length > 2);
  }

  function detectType(stem, opts, container) {
    const t = (container.innerText || '') + ' ' + stem;
    if (/多选/.test(t)) return 'multi';
    if (/判断/.test(t)) return 'judge';
    if (/填空/.test(t)) return 'blank';
    if (/单选/.test(t)) return 'single';
    if (container.querySelector('input[type=text],textarea,[class*="blank"]')) return 'blank';
    const texts = opts.map((o) => o.innerText.trim().replace(/^[A-H][.、)．:：\s]+/i, ''));
    if (texts.length === 2 && texts.every((x) => /^(正确|错误|对|错|√|×|是|否)$/.test(x))) return 'judge';
    if (container.querySelectorAll('input[type=checkbox],.el-checkbox').length) return 'multi';
    return 'single';
  }

  function isSelected(el) {
    if (/selected|active|checked|choosed|is-select/i.test(el.className || '')) return true;
    const inp = el.querySelector('input[type=radio],input[type=checkbox]');
    if (inp && inp.checked) return true;
    return !!el.querySelector('.is-checked,.el-radio.is-checked,.el-checkbox.is-checked');
  }

  // ══════════════════════════ 点击 ══════════════════════════
  function fireClick(el) {
    const r = el.getBoundingClientRect();
    const b = { bubbles: true, cancelable: true, view: W, button: 0, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 };
    try { el.dispatchEvent(new PointerEvent('pointerdown', b)); } catch (e) {}
    el.dispatchEvent(new MouseEvent('mousedown', b));
    try { el.dispatchEvent(new PointerEvent('pointerup', b)); } catch (e) {}
    el.dispatchEvent(new MouseEvent('mouseup', b));
    el.dispatchEvent(new MouseEvent('click', b));
    const inp = el.querySelector('input[type=radio],input[type=checkbox]');
    if (inp) { inp.checked = true; inp.dispatchEvent(new Event('change', { bubbles: true })); inp.dispatchEvent(new Event('input', { bubbles: true })); }
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ══════════════════════════ 答案推导 ══════════════════════════
  async function lookup(q) {
    // 1) 接口直接给了答案
    if (q.apiAnswer) return { ans: q.apiAnswer, how: '接口' };
    // 2) 本地题库
    const e = CFG.bank[q.key] ?? CFG.bank[q.h];
    if (e != null) return { ans: String(e), how: '题库' };
    // 3) 题目内隐藏答案
    const inline = inlineAnswer(q.el);
    if (inline) return { ans: inline, how: '页面' };
    // 4) 模糊匹配
    if (q.key.length >= CFG.fuzzyLen) {
      const head = q.key.slice(0, CFG.fuzzyLen);
      for (const [k, v] of Object.entries(CFG.bank)) if (k.startsWith(head)) return { ans: String(v), how: '模糊' };
    }
    // 5) 都没有 → AI 现算
    return await aiAnswer(q);
  }

  function inlineAnswer(box) {
    const c = box.querySelector('.right-answer,.rightAnswer,.correct-answer,[data-answer],[data-correct],[class*="correct"]');
    if (!c) return '';
    const v = c.dataset?.answer || c.dataset?.correct || c.getAttribute('data-answer') || c.innerText || '';
    const m = String(v).match(/[A-H]{1,8}|正确|错误|对|错/);
    return m ? m[0] : '';
  }

  // ══════════════════════════ AI 实时解题 ══════════════════════════
  const AI_CACHE_KEY = 'zhs_ai_cache_v1';
  let aiCache = {};
  try { aiCache = JSON.parse(localStorage.getItem(AI_CACHE_KEY) || '{}'); } catch (e) { aiCache = {}; }
  const aiCost = { calls: 0, cached: 0, failed: 0 };

  function saveAiCache() {
    try { localStorage.setItem(AI_CACHE_KEY, JSON.stringify(aiCache)); } catch (e) {}
  }

  /** 构造提示词：强制只输出字母，最大程度减少解析失败 */
  function buildAiPrompt(q) {
    const typeName = { single: '单选题', multi: '多选题', judge: '判断题', blank: '填空题' }[q.type] || '单选题';

    if (q.type === 'blank') {
      return `你在做一门大学课程的填空题。\n\n题目：${q.stem}\n\n` +
        `要求：多个空按顺序用 | 分隔（例如：答案一|答案二）。只输出答案本身，不要解释、不要题号、不要引号。` +
        `\n无法确定时只输出 UNKNOWN。`;
    }

    const opts = q.options.map((o) => `${o.letter}. ${o.label}`).join('\n');
    const rule = q.type === 'multi'
      ? '这是多选题。输出所有正确选项的字母，连写、不要空格和逗号（例如 ABC）。'
      : q.type === 'judge'
        ? '这是判断题。题干说法正确输出 A，错误输出 B。'
        : '这是单选题。输出唯一正确选项的字母（例如 A）。';

    return `你在解答一道大学课程的${typeName}。\n\n题目：${q.stem}\n\n选项：\n${opts}\n\n${rule}\n\n` +
      `严格要求：只输出答案字母，不要任何解释、标点、空格或多余文字。无法确定时只输出 UNKNOWN。`;
  }

  /** 从模型输出里抠出答案；判断题返回 T/F 交给 targetsFor 处理 */
  function parseAiAnswer(text) {
    const raw = String(text || '').trim();
    if (!raw) return '';
    if (/UNKNOWN|无法确定|不确定|无法判断/i.test(raw)) return '';

    // 1) 取"独立的字母 token"，避免从 THE / ANSWER 这类单词里截出假答案
    const cleaned = raw.replace(/答案|选项|应选|选择/gi, ' ');
    const tokens = cleaned.toUpperCase().split(/[^A-Z]+/).filter(Boolean);
    const letters = tokens.filter((t) => /^[A-H]{1,8}$/.test(t));
    if (letters.length) return letters[letters.length - 1];   // 结论通常在句尾

    // 2) 判断题：模型可能直接回"正确/错误/对/错/√/×"
    //    先判否定式，避免"不正确"被当成"正确"
    if (/不正确|不对|错误|×|^错/.test(raw)) return 'F';
    if (/正确|√|^对|^是/.test(raw)) return 'T';

    return '';
  }

  async function callAi(messages) {
    const ai = CFG.ai;
    const body = { model: ai.model, messages, temperature: 0, max_tokens: 32, stream: false };

    if (ai.viaProxy) {
      const r = await fetch(ai.proxyUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      return await r.text();
    }

    if (typeof GM_xmlhttpRequest === 'function') {
      return await new Promise((resolve, reject) => {
        GM_xmlhttpRequest({
          method: 'POST',
          url: ai.baseUrl,
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + ai.apiKey },
          data: JSON.stringify(body),
          timeout: ai.timeoutMs,
          onload: (r) => resolve(r.responseText),
          onerror: () => reject(new Error('网络错误')),
          ontimeout: () => reject(new Error('请求超时')),
        });
      });
    }

    const r = await fetch(ai.baseUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + ai.apiKey },
      body: JSON.stringify(body),
    });
    return await r.text();
  }

  /** 让 AI 现算一道题；失败返回 null 交给上层标"未命中" */
  async function aiAnswer(q) {
    const ai = CFG.ai;
    if (!ai.enabled) return null;
    if (!ai.viaProxy && !ai.apiKey) { log('AI 已开但没填 apiKey'); return null; }

    const ck = q.h || hash(q.key);
    if (ai.cache && aiCache[ck]) {
      aiCost.cached++;
      return { ans: aiCache[ck], how: 'AI缓存' };
    }

    const messages = [
      { role: 'system', content: '你是答题引擎，只输出答案字母，从不解释。' },
      { role: 'user', content: buildAiPrompt(q) },
    ];

    for (let attempt = 0; attempt <= ai.retries; attempt++) {
      try {
        const text = await callAi(messages);
        let content = '';
        try {
          const j = JSON.parse(text);
          if (j && j.error) {
            log('AI 报错: ' + String(j.error.message || JSON.stringify(j.error)).slice(0, 100));
            aiCost.failed++;
            return null;
          }
          content = (j?.choices?.[0]?.message?.content) || j?.content || j?.answer || '';
        } catch (e) {
          content = text;   // 代理可能直接回纯文本
        }

        const ans = parseAiAnswer(content);
        aiCost.calls++;
        if (ans) {
          if (ai.cache) { aiCache[ck] = ans; saveAiCache(); }
          return { ans, how: 'AI' };
        }
        aiCost.failed++;
        log('AI 未给出可用答案: ' + String(content).slice(0, 60));
        return null;
      } catch (e) {
        if (attempt >= ai.retries) { aiCost.failed++; log('AI 调用失败: ' + e.message); return null; }
        await sleep(600);
      }
    }
    return null;
  }

  async function remoteLookup(q) {
    if (!CFG.bankUrl) return null;
    try {
      const r = await fetch(CFG.bankUrl, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: q.key, stem: q.stem, type: q.type, options: q.options.map((o) => o.label) }),
      });
      const j = await r.json();
      return j && j.answer ? { ans: String(j.answer), how: '远程' } : null;
    } catch (e) { return null; }
  }

  function targetsFor(q, ans) {
    const a = String(ans).trim();
    if (q.type === 'judge') {
      const up = a.toUpperCase();
      const T = ['T', 'TRUE', '正确', '对', '√', 'A', '是', 'Y'];
      const Fv = ['F', 'FALSE', '错误', '错', '×', 'B', '否', 'N'];
      const wantT = T.includes(up), wantF = Fv.includes(up);
      if (!wantT && !wantF) return [];
      return q.options.filter((o) => {
        const t = o.label.replace(/^[A-H][.、)．:：\s]*/i, '').trim();
        const isT = /^(正确|对|√|是|true)$/i.test(t), isF = /^(错误|错|×|否|false)$/i.test(t);
        return wantT ? isT : isF;
      });
    }
    const letters = a.replace(/[^A-Ha-h]/g, '').toUpperCase();
    if (!letters) return [];
    return q.options.filter((o) => letters.includes(o.letter));
  }

  async function answerOne(q) {
    let hit = await lookup(q);
    if (!hit) hit = await remoteLookup(q);
    if (!hit) { mark(q, 'unknown', CFG.ai.enabled ? 'AI也没把握' : '未命中'); return 'unknown'; }

    if (q.type === 'blank') {
      const ins = [...q.el.querySelectorAll('input[type=text],input:not([type]),textarea')].filter(visible);
      if (!ins.length) { mark(q, 'unknown', '无填空框'); return 'unknown'; }
      const parts = String(hit.ans).split(/[|｜;;]/);
      if (CFG.dryRun) { mark(q, 'dry', '填:' + parts.join(','), hit.how); return 'dry'; }
      ins.forEach((inp, i) => {
        inp.focus(); inp.value = parts[i] ?? parts[0] ?? '';
        inp.dispatchEvent(new Event('input', { bubbles: true }));
        inp.dispatchEvent(new Event('change', { bubbles: true }));
        inp.blur();
      });
      mark(q, 'ok', parts.join(','), hit.how); return 'ok';
    }

    const tg = targetsFor(q, hit.ans);
    if (!tg.length) { mark(q, 'unknown', '答案无法映射:' + hit.ans); return 'unknown'; }

    if (CFG.dryRun) {
      tg.forEach((t) => { t.el.style.outline = '2px solid #2563eb'; t.el.style.borderRadius = '4px'; });
      mark(q, 'dry', tg.map((t) => t.letter).join(''), hit.how);
      return 'dry';
    }

    if (q.type === 'multi') {
      for (const o of q.options) if (o.selected && !tg.includes(o)) { fireClick(o.el); await sleep(CFG.clickSettle); }
    }
    for (const t of tg) if (!isSelected(t.el)) { fireClick(t.el); await sleep(CFG.clickSettle); }

    const ok = tg.every((t) => isSelected(t.el));
    mark(q, ok ? 'ok' : 'warn', tg.map((t) => t.letter).join('') + (ok ? '' : '(未生效)'), hit.how);
    return ok ? 'ok' : 'warn';
  }

  /**
   * 取元素文本，剔除本脚本自己加的标记。
   * 必须这么做：mark() 会往题干里插 [已答 A] 这类标签，
   * 不清掉的话第二次扫描题干就变了，题库 key 对不上 → 全题未命中。
   */
  function stemText(el) {
    if (!el) return '';
    let t = el.innerText || '';
    el.querySelectorAll('.zhs-mark').forEach((m) => {
      const mt = m.innerText || '';
      if (mt) t = t.split(mt).join('');
    });
    return t;
  }

  function mark(q, kind, text, how) {
    const color = { ok: '#16a34a', dry: '#2563eb', warn: '#d97706', unknown: '#dc2626' }[kind] || '#666';
    const label = { ok: '已答', dry: '将选', warn: '待确认', unknown: '未命中' }[kind];

    // 先清掉这道题上旧的标记，避免重复 run 时层层叠加
    q.el.querySelectorAll('.zhs-mark').forEach((m) => m.remove());

    q.el.style.outline = `2px solid ${color}`;
    q.el.style.outlineOffset = '2px';

    const tag = document.createElement('span');
    tag.className = 'zhs-mark';
    tag.textContent = ` [${label} ${text}${how ? ' · ' + how : ''}]`;
    tag.style.cssText = `color:${color};font-weight:700;font-size:12px`;
    (q.el.querySelector('[class*="question-content"],[class*="stem"],[class*="subject"]') || q.el).appendChild(tag);
    q._r = { kind, text, how };
  }

  // ══════════════════════════ 自动点开测验入口 ══════════════════════════
  async function openEntry() {
    const cands = [
      ...document.querySelectorAll('.test-box'),
      ...[...document.querySelectorAll('button,span,div,a')].filter((e) => visible(e) && /^\s*(测试|随堂练习|去测试|开始测试|章节测试)\s*$/.test(e.innerText || '')),
    ].filter(visible);
    if (!cands.length) return false;
    log('找到 ' + cands.length + ' 个测验入口，点第 1 个…');
    if (CFG.dryRun) { cands[0].style.outline = '2px dashed #f59e0b'; return true; }
    fireClick(cands[0]);
    await sleep(1500);
    return true;
  }

  // ══════════════════════════ 主流程 ══════════════════════════
  let running = false, lastQs = [];
  const stat = { ok: 0, dry: 0, warn: 0, unknown: 0 };

  async function run() {
    if (running) return;
    running = true;
    try {
      let qs = scanDom();
      if (!qs.length) { log('页面上没有题目，尝试自动点开入口…'); await openEntry(); await sleep(1800); qs = scanDom(); }
      if (!qs.length) { log('仍未扫到题目。请手动点开测验，或确认这是不是作业/考试页。'); return; }
      lastQs = qs;
      log(`共 ${qs.length} 题｜通道: DOM${SEEN_Q.size ? '+API(' + SEEN_Q.size + '题已缓存)' : ''}｜${CFG.dryRun ? '干跑' : '作答'}`);
      for (const k in stat) stat[k] = 0;
      for (const q of qs) {
        const r = await answerOne(q);
        stat[r] = (stat[r] || 0) + 1;
        updateStat();
        await sleep(CFG.answerDelay);
      }
      log(`完成：✅${stat.ok} 🔵${stat.dry} ⚠️${stat.warn} ❌${stat.unknown}`);
      if (CFG.autoNext && !CFG.dryRun) await nextPage();
      if (CFG.autoSubmit && !CFG.dryRun && !stat.unknown && !stat.warn) await submit();
    } finally { running = false; }
  }

  async function nextPage() {
    const btn = [...document.querySelectorAll('button,a,div,span')].filter(visible)
      .find((e) => /^\s*(下一题|下一页|继续)\s*$/.test(e.innerText || '') && !e.disabled);
    if (btn) { log('翻到下一题/页…'); fireClick(btn); await sleep(1200); await run(); }
  }

  async function submit() {
    const b = [...document.querySelectorAll('button,.btn,a,div,span')].filter(visible)
      .find((e) => /^\s*(提交|保存|交卷|提交答案)\s*$/.test(e.innerText || ''));
    if (b) { log('提交中…'); fireClick(b); await sleep(1500); }
  }

  // ══════════════════════════ UI ══════════════════════════
  const logs = [];
  function log(m) {
    logs.push(new Date().toLocaleTimeString() + ' ' + m);
    const b = document.querySelector('#zhs-log');
    if (b) b.textContent = logs.slice(-8).join('\n');
    console.log('[ZHS]', m);
  }
  function updateStat() {
    const el = document.querySelector('#zhs-stat');
    if (el) el.textContent = `✅${stat.ok} 🔵${stat.dry} ⚠️${stat.warn} ❌${stat.unknown}｜接口 ${SEEN_Q.size}题 / ${API_LOG.length}次`;
    const c = document.querySelector('#zhs-ai-cost');
    if (c) {
      c.textContent = CFG.ai.enabled
        ? `调用 ${aiCost.calls} · 缓存 ${aiCost.cached} · 失败 ${aiCost.failed}`
        : '未启用';
    }
  }

  function buildUI() {
    if (document.querySelector('#zhs-panel') || !document.body) return;
    const p = document.createElement('div');
    p.id = 'zhs-panel';
    p.style.cssText = 'position:fixed;top:14px;right:14px;z-index:2147483647;width:302px;background:#fff;border:1px solid #e5e7eb;border-radius:12px;box-shadow:0 12px 34px rgba(0,0,0,.2);font:13px/1.55 -apple-system,"Microsoft YaHei",sans-serif;color:#111';
    p.innerHTML = `
      <div style="padding:10px 12px;background:#0ea5e9;color:#fff;border-radius:12px 12px 0 0;display:flex;justify-content:space-between">
        <b>智慧树答题 v2</b><span id="zhs-x" style="cursor:pointer">✕</span>
      </div>
      <div style="padding:10px 12px">
        <div id="zhs-stat" style="margin-bottom:8px;color:#374151;font-size:12px">就绪</div>
        <label style="display:flex;gap:6px;align-items:center;margin-bottom:5px"><input type="checkbox" id="zhs-dry" checked> 干跑（只标注不点）</label>
        <label style="display:flex;gap:6px;align-items:center;margin-bottom:5px"><input type="checkbox" id="zhs-next" checked> 自动翻下一题</label>
        <label style="display:flex;gap:6px;align-items:center;margin-bottom:5px"><input type="checkbox" id="zhs-sub"> 答完自动提交</label>
        <label style="display:flex;gap:6px;align-items:center;margin-bottom:8px">间隔 <input type="number" id="zhs-delay" value="900" min="200" step="100" style="width:66px;padding:2px 4px;border:1px solid #d1d5db;border-radius:5px">ms</label>
        <div style="border-top:1px dashed #e5e7eb;margin:6px 0 8px;padding-top:8px">
          <label style="display:flex;gap:6px;align-items:center;margin-bottom:5px;font-weight:600">
            <input type="checkbox" id="zhs-ai"> AI 实时解题
          </label>
          <div id="zhs-ai-box" style="display:none">
            <input id="zhs-ai-key" placeholder="API Key (sk-...)" style="width:100%;box-sizing:border-box;padding:4px 6px;border:1px solid #d1d5db;border-radius:5px;margin-bottom:4px;font-size:11px">
            <div style="display:flex;gap:4px;margin-bottom:4px">
              <input id="zhs-ai-model" value="deepseek-chat" title="模型" style="flex:1;min-width:0;padding:4px 6px;border:1px solid #d1d5db;border-radius:5px;font-size:11px">
              <input id="zhs-ai-url" value="https://api.deepseek.com/chat/completions" title="接口地址" style="flex:1.7;min-width:0;padding:4px 6px;border:1px solid #d1d5db;border-radius:5px;font-size:11px">
            </div>
            <label style="display:flex;gap:5px;align-items:center;font-size:11px;color:#6b7280">
              <input type="checkbox" id="zhs-ai-proxy"> 走本地代理(bank-server /ai)
            </label>
            <div style="font-size:11px;color:#9ca3af;margin-top:3px">AI: <span id="zhs-ai-cost">未调用</span></div>
          </div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap">
          <button id="zhs-go" style="flex:1;padding:7px;background:#16a34a;color:#fff;border:0;border-radius:7px;cursor:pointer">开始</button>
          <button id="zhs-open" style="flex:1;padding:7px;background:#fef3c7;border:1px solid #f59e0b;border-radius:7px;cursor:pointer">点开入口</button>
          <button id="zhs-scan" style="padding:7px 8px;background:#f3f4f6;border:1px solid #d1d5db;border-radius:7px;cursor:pointer">扫描</button>
          <button id="zhs-api" style="padding:7px 8px;background:#f3f4f6;border:1px solid #d1d5db;border-radius:7px;cursor:pointer">接口数据</button>
        </div>
        <div id="zhs-log" style="margin-top:8px;font-size:11px;color:#6b7280;white-space:pre-wrap;max-height:110px;overflow:auto"></div>
      </div>`;
    document.body.appendChild(p);

    p.querySelector('#zhs-x').onclick = () => p.remove();
    p.querySelector('#zhs-dry').onchange = (e) => (CFG.dryRun = e.target.checked);
    p.querySelector('#zhs-next').onchange = (e) => (CFG.autoNext = e.target.checked);
    p.querySelector('#zhs-sub').onchange = (e) => (CFG.autoSubmit = e.target.checked);
    p.querySelector('#zhs-delay').onchange = (e) => (CFG.answerDelay = +e.target.value || 900);

    // AI 区块
    const aiChk = p.querySelector('#zhs-ai');
    const aiBox = p.querySelector('#zhs-ai-box');
    aiChk.onchange = (e) => {
      CFG.ai.enabled = e.target.checked;
      aiBox.style.display = e.target.checked ? 'block' : 'none';
      log(e.target.checked ? 'AI 通道已开启（题库没命中时现算）' : 'AI 通道已关闭');
    };
    p.querySelector('#zhs-ai-key').oninput = (e) => (CFG.ai.apiKey = e.target.value.trim());
    p.querySelector('#zhs-ai-model').oninput = (e) => (CFG.ai.model = e.target.value.trim());
    p.querySelector('#zhs-ai-url').oninput = (e) => (CFG.ai.baseUrl = e.target.value.trim());
    p.querySelector('#zhs-ai-proxy').onchange = (e) => (CFG.ai.viaProxy = e.target.checked);
    p.querySelector('#zhs-go').onclick = run;
    p.querySelector('#zhs-open').onclick = openEntry;
    p.querySelector('#zhs-scan').onclick = () => {
      const qs = scanDom(); lastQs = qs;
      log('扫到 ' + qs.length + ' 题');
      qs.forEach((q) => { q.el.style.outline = '2px dashed #0ea5e9'; });
      console.table(qs.map((q) => ({ '#': q.index + 1, 题型: q.type, 题干: q.stem.slice(0, 36), 选项: q.options.length, 接口答案: q.apiAnswer || '-' })));
    };
    p.querySelector('#zhs-api').onclick = () => {
      console.log('=== 接口缓存题目 ===', [...SEEN_Q.values()]);
      console.log('=== 请求日志 ===', API_LOG);
      log('已把 ' + SEEN_Q.size + ' 题 / ' + API_LOG.length + ' 请求打到控制台(F12)');
    };
    log('就绪。先点「扫描」确认题目能识别，再关掉干跑点「开始」。');
  }

  // 控制台 API
  W.ZHS = {
    cfg: CFG, api: API, scan: scanDom, run, open: openEntry,
    bank: CFG.bank,
    load(o) { Object.assign(CFG.bank, o); log('题库载入 ' + Object.keys(CFG.bank).length + ' 条'); },
    seen: () => [...SEEN_Q.values()],
    requests: () => API_LOG,
    dry(v) { CFG.dryRun = v; const d = document.querySelector('#zhs-dry'); if (d) d.checked = v; },

    // ── AI 相关 ──
    ai: CFG.ai,
    aiOn(key, model, baseUrl) {
      CFG.ai.enabled = true;
      if (key) CFG.ai.apiKey = key;
      if (model) CFG.ai.model = model;
      if (baseUrl) CFG.ai.baseUrl = baseUrl;
      const c = document.querySelector('#zhs-ai');
      if (c) { c.checked = true; c.dispatchEvent(new Event('change')); }
      log('AI 已开: ' + CFG.ai.model + ' @ ' + CFG.ai.baseUrl);
    },
    aiCost: () => ({ ...aiCost }),
    aiCacheSize: () => Object.keys(aiCache).length,
    aiCacheClear() { aiCache = {}; saveAiCache(); log('AI 缓存已清空'); },
    /** 单题试算，排查提示词/解析问题用 */
    async aiProbe(stem, options) {
      const q = {
        stem, key: norm(stem), h: hash(norm(stem)),
        type: options && options.length === 2 ? 'judge' : 'single',
        options: (options || ['A项', 'B项']).map((label, i) => ({ letter: String.fromCharCode(65 + i), label })),
      };
      const r = await aiAnswer(q);
      console.log('[ZHS.aiProbe]', q.type, '→', r);
      return r;
    },
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', buildUI);
  else buildUI();
  setTimeout(buildUI, 1500);
})();
