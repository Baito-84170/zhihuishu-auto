// Run with Node.js. Executes the actual UI script against an offline DOM stub.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.value = '';
    this.style = {};
    this.checked = false;
    this.disabled = false;
    const classes = new Set();
    this.classList = {
      add: name => classes.add(name),
      remove: name => classes.delete(name),
      contains: name => classes.has(name),
      toggle(name, force) {
        const enabled = force === undefined ? !classes.has(name) : force;
        if (enabled) classes.add(name); else classes.delete(name);
        return enabled;
      }
    };
  }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  async dispatch(name, event = {}) {
    for (const fn of this.listeners[name] || []) await fn(event);
  }
  appendChild(child) {
    if (child.fragment) this.children.push(...child.children);
    else this.children.push(child);
  }
  removeChild(child) { this.children.splice(this.children.indexOf(child), 1); }
  get childElementCount() { return this.children.length; }
  get firstChild() { return this.children[0]; }
  set textContent(value) { this.text = value; this.children = []; }
  get textContent() { return this.text; }
}

async function main() {
  const html = fs.readFileSync(`${__dirname}/webui.html`, 'utf8');
  const script = html.match(/<script\b[^>]*>([\s\S]*?)<\/script>/i)[1];
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)]
    .map(match => [match[1], new Element()]));
  const get = id => elements.get(id);
  get('wizard').classList.add('hidden');
  const actionButtons = ['scan', 'dry', 'run', 'stop', 'clear'].map(action => {
    const button = new Element(); button.dataset.act = action; return button;
  });
  const modeButtons = ['exam', 'mastery', 'chapters'].map(mode => {
    const button = new Element(); button.dataset.mode = mode; return button;
  });
  get('modeSeg').querySelectorAll = () => modeButtons;
  const document = new Element();
  document.getElementById = get;
  document.querySelectorAll = () => actionButtons;
  document.createElement = () => new Element();
  document.createDocumentFragment = () => Object.assign(new Element(), {fragment: true});
  const requests = [], timers = [];
  let state = {
    status: '就绪', dot: '', hint: '', busy: false, mode: 'exam', bank: 0,
    mastery: {auto_submit: true, skip_done: true, limit: 0, target_pct: 100},
    setup: {needed: true}, samples: 1, cursor: 2100,
    lines: Array.from({length: 2100}, (_, i) => [i + 1, `line ${i + 1}`, 'norm'])
  };
  const context = {
    document, console, URLSearchParams, location: {search: ''},
    confirm: () => true, alert: message => { throw new Error(message); },
    setTimeout: (fn, delay) => { timers.push({fn, delay}); return timers.length; },
    fetch: async (url, options = {}) => {
      requests.push({url, options});
      return {json: async () => url.startsWith('/api/state') ? state : {ok: true}};
    }
  };
  vm.runInNewContext(script, context, {filename: 'webui.html'});
  await new Promise(setImmediate);
  assert.equal(get('wizard').classList.contains('hidden'), false);
  assert.equal(get('log').childElementCount, 2000);
  console.log('PASS: log entries stay within 2000');

  get('wizard-close').onclick();
  assert.equal(get('wizard').classList.contains('hidden'), true);
  state = {...state, lines: []};
  await get('reset-ai').dispatch('click', {preventDefault() {}});
  assert.equal(get('wizard').classList.contains('hidden'), false);
  console.log('PASS: resetting AI reopens a dismissed wizard');

  await document.dispatch('keydown', {key: 'Escape', preventDefault() {}});
  const stops = requests.filter(r => r.url === '/api/action' &&
    JSON.parse(r.options.body).action === 'stop');
  assert.equal(stops.length, 1);
  console.log('PASS: Escape sends exactly one stop request');

  state = {...state, busy: true};
  await timers.find(timer => timer.delay === 320).fn();
  for (const id of ['mAutoBox', 'mSkipBox', 'mLimit', 'mTarget', 'mSamples']) {
    assert.equal(get(id).disabled, true, id);
  }
  assert.equal(actionButtons.find(button => button.dataset.act === 'stop').disabled, false);
  console.log('PASS: running jobs disable settings and keep stop available');
  state = {...state, mode: 'chapters', busy: false};
  await timers.find(timer => timer.delay === 320).fn();
  assert.equal(get('f-mode').textContent, '章节作业全自动');
  assert.equal(modeButtons.find(button => button.dataset.mode === 'chapters').classList.contains('on'), true);
  console.log('PASS: chapter mode is restored from backend state');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
