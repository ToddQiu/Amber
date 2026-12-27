const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync('src/quant_news_monitor/ui/portfolio_records.js', 'utf8');
const snapshot = (budget = 500) => ({
  meetings: [{id:'m1', name:'晨会'}], execution: {budget},
});

function setup() {
  const requests = [], toasts = [], portfolioContext = {id:'a'};
  const window = {confirm: () => false, addEventListener(type, fn) { this[type] = fn; }};
  const panel = {
    hidden:true, note:{}, setAttribute() {},
    set textContent(text) { this.message = text; this.form = null; },
    set innerHTML(html) {
      const elements = {};
      for (const [, key, value] of html.matchAll(/<input name="([^"]+)" type="[^"]+" value="([^"]*)"/g)) {
        elements[key] = {value, addEventListener() {}};
      }
      if (elements.name) elements.meeting_id = {value:html.match(/<option value="([^"]+)" selected>/)?.[1] || ''};
      else for (const market of ['SH', 'SZ']) elements[market + '_quota_estimate'] = {};
      this.form = {elements, dataset:{}, querySelector: () => ({})};
      this.save = {};
    },
    querySelector(key) {
      if (key === 'form') return this.form;
      if (key === 'footer .form-note') return this.note;
    },
    querySelectorAll(key) {
      return key === 'button' ? [this.save] : [this.save, ...Object.values(this.form.elements)];
    },
    submit() { this.form.onsubmit({preventDefault() {}}); },
  };
  vm.runInNewContext(source, {
    window, document:{getElementById: () => panel}, portfolioContext, state:{},
    FormData: function (form) { return Object.entries(form.elements).map(([k, field]) => [k, field.value]); },
    api: (path, options) => new Promise((resolve, reject) => requests.push({path, options, resolve, reject})),
    showToast: message => toasts.push(message),
  });
  return {window, panel, requests, toasts, portfolioContext, records:window.PortfolioRecords};
}

async function loaded() {
  const h = setup();
  const opening = h.records.open('meetings');
  h.requests[0].resolve(snapshot());
  await opening;
  return h;
}

test('switching panels uses the last same-book records and keeps them visible if the refresh fails', async () => {
  const {records, requests, panel, toasts} = await loaded();
  panel.form.elements.meeting_id.onchange({target:{value:'m1'}});
  const opening = records.open('execution');
  assert.equal(panel.form.elements.budget.value, '500');
  assert.equal(panel.save.disabled, true);
  requests[1].reject(new Error('offline'));
  await opening;
  assert.match(panel.note.textContent, /更新失败/);
  assert.deepEqual(toasts, ['offline']);
  assert.equal(panel.form.elements.budget.value, '500');
  panel.submit();
  assert.equal(requests.length, 2);
  const returning = records.open('meetings');
  assert.equal(panel.form.elements.name.value, '晨会');
  requests[2].resolve({meetings:[], execution:{}});
  await returning;
  assert.equal(panel.form.elements.meeting_id.value, '');
});

test('matching refresh preserves input and a late older read cannot replace a save', async () => {
  const {records, requests, panel} = await loaded();
  records.hide();
  const stale = records.open('meetings');
  const opening = records.open('execution');
  const form = panel.form;
  form.elements.budget.value = '700';
  panel.submit();
  assert.equal(requests.length, 3);
  requests[2].resolve(snapshot());
  await opening;
  assert.equal(panel.form, form);
  assert.equal(panel.save.disabled, false);
  assert.equal(records.canLeave(), false);
  panel.submit();
  assert.equal(requests[3].options.body.execution.budget, '700');
  assert.equal(records.canLeave(), false);
  requests[3].resolve(snapshot(700));
  await new Promise(setImmediate);
  assert.equal(records.canLeave(), true);
  requests[1].resolve(snapshot(100));
  await stale;
  records.hide();
  const next = records.open('execution');
  assert.equal(panel.form.elements.budget.value, '700');
  requests[4].resolve(snapshot(800));
  await next;
  assert.equal(panel.form.elements.budget.value, '800');
});

test('a concurrent change cannot overwrite a draft or be silently overwritten by it', async () => {
  const {records, requests, panel, window} = await loaded();
  const opening = records.open('execution');
  panel.form.elements.budget.value = '900';
  requests[1].resolve(snapshot(800));
  await opening;
  assert.equal(panel.form.elements.budget.value, '900');
  assert.match(panel.note.textContent, /已保留输入/);
  panel.submit();
  assert.equal(requests.length, 2);
  assert.equal(records.canLeave(), false);
  window.confirm = () => true;
  assert.equal(records.canLeave(), true);
});

test('a book change clears cached records and ignores a late response from the previous book', async () => {
  const {records, requests, panel, window, portfolioContext} = await loaded();
  const old = records.open('execution');
  portfolioContext.id = 'b';
  window['portfolio-change']();
  const next = records.open('execution');
  assert.equal(panel.form, null);
  assert.match(requests[2].path, /portfolio_id=b$/);
  requests[2].resolve(snapshot(900));
  await next;
  requests[1].resolve(snapshot(100));
  await old;
  records.hide();
  const again = records.open('execution');
  assert.equal(panel.form.elements.budget.value, '900');
  requests[3].resolve(snapshot(900));
  await again;
});

test('an old form and its pending save cannot write to or redraw a different book', async () => {
  const {records, requests, panel, window, portfolioContext, toasts} = await loaded();
  const oldForm = panel.form;
  oldForm.elements.name.value = '旧组合';
  panel.submit();
  assert.equal(oldForm.elements.name.disabled, true);
  assert.equal(requests[1].options.body.portfolio_id, 'a');
  portfolioContext.id = 'b';
  window['portfolio-change']();
  const opening = records.open('execution');
  requests[2].resolve(snapshot(900));
  await opening;
  oldForm.onsubmit({preventDefault() {}});
  assert.equal(requests.length, 3);
  requests[1].resolve(snapshot(100));
  await new Promise(setImmediate);
  assert.deepEqual(toasts, []);
  assert.equal(panel.form.elements.budget.value, '900');
  assert.equal(panel.save.disabled, false);
});
