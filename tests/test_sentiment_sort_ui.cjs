const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

function setup({saved = null, blocked = false} = {}) {
  const store = new Map(saved ? [['quantify.overview.sentimentSort', saved]] : []);
  const control = {value: '', addEventListener(name, handler) {this[name] = handler;}};
  const context = vm.createContext({
    document: {addEventListener() {}, getElementById() {return control;}},
    window: {localStorage: {
      getItem(key) {if (blocked) throw Error('disabled'); return store.get(key);},
      setItem(key, value) {if (blocked) throw Error('disabled'); store.set(key, value);},
    }},
  });
  vm.runInContext(readFileSync(resolve(__dirname, '../src/quant_news_monitor/ui/app.js'), 'utf8'), context);
  return {store, control, context, run: code => vm.runInContext(code, context)};
}

const data = {
  watchlist: ['EMPTY', 'UP', 'DOWN', 'NEUTRAL'].map(symbol => ({market: 'US', symbol})),
  sentiment_by_symbol: [
    {market:'US', symbol:'UP', average_score:.5, directional_count:3, news_count:4},
    {market:'US', symbol:'DOWN', average_score:-.8, directional_count:2, news_count:2},
    {market:'US', symbol:'NEUTRAL', average_score:0, directional_count:4, news_count:10},
  ],
};

test('sorts all modes and keeps missing observations last without mutating the input', () => {
  const {context, run} = setup();
  context.data = structuredClone(data);
  const before = JSON.stringify(context.data);
  for (const [mode, expected] of Object.entries({
    strength: ['DOWN','UP','NEUTRAL','EMPTY'], bullish: ['UP','NEUTRAL','DOWN','EMPTY'],
    bearish: ['DOWN','NEUTRAL','UP','EMPTY'], news: ['NEUTRAL','UP','DOWN','EMPTY'],
    watchlist: ['EMPTY','UP','DOWN','NEUTRAL'],
  })) {
    assert.deepEqual(Array.from(run(`sortedPulseRows(data, '${mode}').map(r=>r.watch.symbol)`)), expected);
  }
  assert.equal(JSON.stringify(context.data), before);
});

test('sorts the complete pool before the twelve-item overview limit', () => {
  const {context, run} = setup();
  context.data = {watchlist: Array.from({length:20}, (_, i)=>({market:'US', symbol:String(i)})),
    sentiment_by_symbol: Array.from({length:20}, (_, i)=>({market:'US', symbol:String(i), average_score:i/20, news_count:1}))};
  assert.equal(run("sortedPulseRows(data, 'bullish').slice(0,12)[0].watch.symbol"), '19');
  assert.equal(run("sortedPulseRows(data, 'bullish').slice(0,12).length"), 12);
});

test('null and nonfinite scores never become meaningful zero scores', () => {
  const {context, run} = setup();
  context.data = structuredClone(data);
  context.data.sentiment_by_symbol.push({market:'US',symbol:'EMPTY',average_score:null,news_count:0});
  assert.equal(run("sortedPulseRows(data, 'bullish').at(-1).watch.symbol"), 'EMPTY');
  context.data.sentiment_by_symbol.at(-1).average_score = Infinity;
  assert.equal(run("sortedPulseRows(data, 'bearish').at(-1).watch.symbol"), 'EMPTY');
});

test('ties retain original pool order and empty pools are supported', () => {
  const {context, run} = setup();
  context.data = {watchlist:data.watchlist};
  assert.deepEqual(Array.from(run("sortedPulseRows(data, 'strength').map(r=>r.watch.symbol)")), ['EMPTY','UP','DOWN','NEUTRAL']);
  assert.equal(run('sortedPulseRows({}).length'), 0);
});

test('restores the preference and rerenders immediately without a network request', () => {
  const {control, store, context, run} = setup({saved:'bearish'});
  context.data = data;
  run('state.dashboard = data; var renders = 0; renderPulse = () => {renders++;}; bindPulseSortControl();');
  assert.equal(control.value, 'bearish');
  control.value = 'news';
  control.change();
  assert.equal(run('state.pulseSort'), 'news');
  assert.equal(run('renders'), 1);
  assert.equal(store.get('quantify.overview.sentimentSort'), 'news');
  assert.equal(run('sortedPulseRows(data)[0].watch.symbol'), 'NEUTRAL');
});

test('invalid preferences and unavailable browser storage are safe', () => {
  for (const options of [{saved:'unknown'}, {blocked:true}]) {
    const {control, run} = setup(options);
    run('bindPulseSortControl()');
    assert.equal(control.value, 'strength');
    control.value = 'bullish';
    control.change();
    assert.equal(run('state.pulseSort'), 'bullish');
  }
});
