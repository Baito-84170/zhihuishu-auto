/**
 * 逻辑回归测试 — 验证 zhihuishu-auto.user.js 里的答题判断逻辑
 * 运行: node test-logic.js
 *
 * 这里的函数实现与 zhihuishu-auto.user.js 中的同名函数逐字一致，
 * 脚本改动时请同步这里。
 */

const PUNCT = /[\s\u00a0，,。.、；;：:！!？?"'“”‘’（）()【】\[\]〈〉《》<>·—\-_+=/*@#￥$%^&|\\~`]/g;

function norm(s) {
  return String(s || '')
    .replace(/^\s*(?:\d+[.、)]|第\s*\d+\s*题)\s*/, '')
    .replace(/[（(]\s*[）)]/g, '')
    .replace(PUNCT, '').toLowerCase();
}

function detectType(stem, optTexts = []) {
  const t = stem;
  if (/多选/.test(t)) return 'multi';
  if (/判断/.test(t)) return 'judge';
  if (/填空/.test(t)) return 'blank';
  if (/单选/.test(t)) return 'single';
  if (optTexts.length === 2 && optTexts.every((x) => /^(正确|错误|对|错|√|×|是|否)$/.test(x.trim()))) return 'judge';
  return 'single';
}

function targetsFor(type, options, ans) {
  const a = String(ans).trim();
  if (type === 'judge') {
    const up = a.toUpperCase();
    const T = ['T', 'TRUE', '正确', '对', '√', 'A', '是', 'Y'];
    const F = ['F', 'FALSE', '错误', '错', '×', 'B', '否', 'N'];
    const wantT = T.includes(up), wantF = F.includes(up);
    if (!wantT && !wantF) return [];
    return options.filter((o) => {
      const t = o.label.replace(/^[A-H][.、)．:：\s]*/i, '').trim();
      const isT = /^(正确|对|√|是|true)$/i.test(t);
      const isF = /^(错误|错|×|否|false)$/i.test(t);
      return wantT ? isT : isF;
    }).map((o) => o.letter);
  }
  const letters = a.replace(/[^A-Ha-h]/g, '').toUpperCase();
  if (!letters) return [];
  return options.filter((o) => letters.includes(o.letter)).map((o) => o.letter);
}

// ───────────────────────── 测试框架 ─────────────────────────
let pass = 0, fail = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗\x1b[0m ${name}\n      期望 ${w}\n      实际 ${g}`); }
}

// 构造选项
const mkOpts = (labels) => labels.map((label, i) => ({
  letter: String.fromCharCode(65 + i),
  label,
}));

// ───────────────────────── 1. 归一化 ─────────────────────────
console.log('\n[1] 题干归一化（决定题库能不能命中）');
eq('去题号前缀',
  norm('1. 国家安全的内涵是什么'),
  norm('国家安全的内涵是什么'));
eq('去中文题号',
  norm('第3题 总体国家安全观'),
  norm('总体国家安全观'));
eq('去空括号占位',
  norm('国家安全包括（  ）方面'),
  norm('国家安全包括方面'));
eq('去标点与空格',
  norm('国家安全，包括：政治、军事。'),
  norm('国家安全包括政治军事'));
eq('大小写不敏感',
  norm('ABC 测试'),
  norm('abc测试'));
eq('全角括号',
  norm('什么是国家（security）安全'),
  norm('什么是国家security安全'));

// ───────────────────────── 2. 题型判定 ─────────────────────────
console.log('\n[2] 题型判定（决定单选还是多选）');
eq('含"多选"→ multi', detectType('（多选题）以下哪些属于国家安全'), 'multi');
eq('含"判断"→ judge', detectType('（判断题）国家安全只包括军事安全'), 'judge');
eq('含"填空"→ blank', detectType('（填空题）国家安全的核心是____'), 'blank');
eq('含"单选"→ single', detectType('（单选题）国家安全的核心是'), 'single');
eq('无标注+两选项为正确/错误 → judge',
  detectType('国家安全只包括军事安全', ['正确', '错误']), 'judge');
eq('无标注+两选项为对/错 → judge',
  detectType('这个说法对吗', ['对', '错']), 'judge');
eq('无标注+四选项 → single',
  detectType('国家安全的核心是', ['人民安全', '政治安全', '经济安全', '军事安全']), 'single');

// ───────────────────────── 3. 单选映射 ─────────────────────────
console.log('\n[3] 单选：答案字母 → 选项');
const single4 = mkOpts(['人民安全', '政治安全', '经济安全', '军事安全']);
eq('答案 A', targetsFor('single', single4, 'A'), ['A']);
eq('答案 C', targetsFor('single', single4, 'C'), ['C']);
eq('答案带点 "B."', targetsFor('single', single4, 'B.'), ['B']);
eq('答案小写 "d"', targetsFor('single', single4, 'd'), ['D']);
eq('答案带文字 "答案：A"', targetsFor('single', single4, '答案：A'), ['A']);
eq('非法答案 → 空', targetsFor('single', single4, '不知道'), []);
eq('空答案 → 空', targetsFor('single', single4, ''), []);

// ───────────────────────── 4. 多选映射 ─────────────────────────
console.log('\n[4] 多选：答案字母串 → 多个选项');
const multi4 = mkOpts(['政治安全', '军事安全', '经济安全', '文化安全']);
eq('答案 ABC → A,B,C', targetsFor('multi', multi4, 'ABC'), ['A', 'B', 'C']);
eq('答案 ABD → A,B,D', targetsFor('multi', multi4, 'ABD'), ['A', 'B', 'D']);
eq('答案带分隔符 A,B', targetsFor('multi', multi4, 'A,B'), ['A', 'B']);
eq('答案乱序 CA → A,C（按选项顺序输出）', targetsFor('multi', multi4, 'CA'), ['A', 'C']);
eq('答案 ABCD → 全选', targetsFor('multi', multi4, 'ABCD'), ['A', 'B', 'C', 'D']);

// ───────────────────────── 5. 判断映射 ─────────────────────────
console.log('\n[5] 判断：T/F 与"正确/错误"互转');
const judgeOpts = mkOpts(['正确', '错误']);
eq('答案 T → 正确', targetsFor('judge', judgeOpts, 'T'), ['A']);
eq('答案 F → 错误', targetsFor('judge', judgeOpts, 'F'), ['B']);
eq('答案 "正确"', targetsFor('judge', judgeOpts, '正确'), ['A']);
eq('答案 "错误"', targetsFor('judge', judgeOpts, '错误'), ['B']);
eq('答案 "√"', targetsFor('judge', judgeOpts, '√'), ['A']);
eq('答案 "×"', targetsFor('judge', judgeOpts, '×'), ['B']);
eq('答案 "对"', targetsFor('judge', judgeOpts, '对'), ['A']);
eq('答案 "错"', targetsFor('judge', judgeOpts, '错'), ['B']);

const judgeOpts2 = mkOpts(['对', '错']);
eq('选项是"对/错" + 答案 T', targetsFor('judge', judgeOpts2, 'T'), ['A']);
eq('选项是"对/错" + 答案 F', targetsFor('judge', judgeOpts2, 'F'), ['B']);

const judgeOpts3 = mkOpts(['√', '×']);
eq('选项是"√/×" + 答案 T', targetsFor('judge', judgeOpts3, 'T'), ['A']);
eq('选项是"√/×" + 答案 F', targetsFor('judge', judgeOpts3, 'F'), ['B']);

// ───────────────────────── 6. 端到端场景 ─────────────────────────
console.log('\n[6] 端到端：从题干+选项+答案到实际点击目标');

function scenario(stem, optTexts, bankAnswer) {
  const type = detectType(stem, optTexts);
  const opts = mkOpts(optTexts);
  return { type, targets: targetsFor(type, opts, bankAnswer) };
}

eq('真实题目1（多选）',
  scenario('（多选题）总体国家安全观涵盖的领域包括', ['政治安全', '军事安全', '经济安全', '文化安全'], 'ABC'),
  { type: 'multi', targets: ['A', 'B', 'C'] });

eq('真实题目2（判断）',
  scenario('（判断题）国家安全只包括军事安全', ['正确', '错误'], 'F'),
  { type: 'judge', targets: ['B'] });

eq('真实题目3（单选）',
  scenario('（单选题）总体国家安全观的核心是', ['人民安全', '政治安全', '经济安全', '军事安全'], 'A'),
  { type: 'single', targets: ['A'] });

eq('真实题目4（无标注四选项，靠选项数推断单选）',
  scenario('维护政治安全的方法和途径不包括', ['坚持党的领导', '推进法治建设', '放弃意识形态斗争', '加强国际 cooperation'], 'C'),
  { type: 'single', targets: ['C'] });

// ───────────────────────── 7. AI 输出解析 ─────────────────────────
console.log('\n[7] AI 输出解析（模型回什么都要能抠出答案）');

function parseAiAnswer(text) {
  const raw = String(text || '').trim();
  if (!raw) return '';
  if (/UNKNOWN|无法确定|不确定|无法判断/i.test(raw)) return '';
  const cleaned = raw.replace(/答案|选项|应选|选择/gi, ' ');
  const tokens = cleaned.toUpperCase().split(/[^A-Z]+/).filter(Boolean);
  const letters = tokens.filter((t) => /^[A-H]{1,8}$/.test(t));
  if (letters.length) return letters[letters.length - 1];
  if (/不正确|不对|错误|×|^错/.test(raw)) return 'F';
  if (/正确|√|^对|^是/.test(raw)) return 'T';
  return '';
}

eq('纯字母 "A"', parseAiAnswer('A'), 'A');
eq('多选 "ABC"', parseAiAnswer('ABC'), 'ABC');
eq('带前缀 "答案：B"', parseAiAnswer('答案：B'), 'B');
eq('带前缀 "正确答案是C"', parseAiAnswer('正确答案是C'), 'C');
eq('带标点 "A。"', parseAiAnswer('A。'), 'A');
eq('英文 "The answer is D"', parseAiAnswer('The answer is D'), 'D');
eq('小写 "b"', parseAiAnswer('b'), 'B');
eq('判断题回"正确"→ T', parseAiAnswer('正确'), 'T');
eq('判断题回"错误"→ F', parseAiAnswer('错误'), 'F');
eq('判断题回"对"→ T', parseAiAnswer('对'), 'T');
eq('判断题回"错"→ F', parseAiAnswer('错'), 'F');
eq('判断题回"√"→ T', parseAiAnswer('√'), 'T');
eq('判断题回"×"→ F', parseAiAnswer('×'), 'F');
eq('否定"不正确"→ F（不能误判成T）', parseAiAnswer('不正确'), 'F');
eq('拒答 "UNKNOWN"→ 空', parseAiAnswer('UNKNOWN'), '');
eq('拒答 "无法确定"→ 空', parseAiAnswer('无法确定'), '');
eq('空串 → 空', parseAiAnswer(''), '');
eq('废话无答案 → 空', parseAiAnswer('这道题很难'), '');

// 判断题链路打通: AI 回 "正确" → 映射到选项
console.log('\n[8] 判断题全链路（AI回中文 → 点到选项）');
const judgeFlow = (aiText) => {
  const type = 'judge';
  const opts = mkOpts(['正确', '错误']);
  return targetsFor(type, opts, parseAiAnswer(aiText));
};
eq('AI回"正确" → 选中A', judgeFlow('正确'), ['A']);
eq('AI回"错误" → 选中B', judgeFlow('错误'), ['B']);
eq('AI回"√" → 选中A', judgeFlow('√'), ['A']);
eq('AI回"A" → 选中A', judgeFlow('A'), ['A']);

// ───────────────────────── 结果 ─────────────────────────
console.log('\n' + '='.repeat(52));
console.log(`通过 ${pass} / 失败 ${fail} / 共 ${pass + fail}`);
console.log('='.repeat(52));
process.exit(fail === 0 ? 0 : 1);
