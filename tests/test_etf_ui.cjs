const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const vm = require('node:vm');

function setup() {
  const context = vm.createContext({document:{addEventListener() {}}, URL, URLSearchParams,
    instrumentName:item=>({'CN:601169.SS':'北京银行','HK:0700':'腾讯控股','US:MU':'Micron Technology, Inc.'}[item.target] || item.name)});
  vm.runInContext(readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/research.js'),'utf8'), context);
  return code => {const value=vm.runInContext(code,context);return value===undefined ? undefined : JSON.parse(JSON.stringify(value));};
}
const fixtures = `
var a={holdings:[
 {name:'Company A',symbol:'AAA',key:'US:AAA',type:'stock',weight:5,source_row:1},
 {name:'Company A',symbol:'AAA',key:'US:AAA',type:'stock',weight:2,source_row:2},
 {name:'Company B',symbol:'BBB',key:'US:BBB',type:'stock',weight:3,source_row:3},
 {name:'Cash',symbol:'USD',key:'',type:'cash',weight:1,source_row:4},
 {name:'Payables',symbol:'',key:'',type:'other',weight:-.3,source_row:5},
 {name:'Unmatched',symbol:'?',key:'',type:'stock',weight:.2,source_row:6}
]};
var b={holdings:[
 {name:'Company A',symbol:'AAA',key:'US:AAA',type:'stock',weight:4,source_row:1},
 {name:'Other market',symbol:'BBB LN',key:'GB:BBB',type:'stock',weight:8,source_row:2},
 {name:'Short',symbol:'BBB',key:'US:BBB',type:'stock',weight:-2,source_row:3},
 {name:'Cash',symbol:'USD',key:'',type:'cash',weight:10,source_row:4}
]};`;

test('statistics aggregate duplicate stock rows but preserve source totals and negative items',()=>{
  const run=setup();run(fixtures);
  const stats=run('etfStatistics(a)');
  assert.equal(stats.stocks,4);assert.equal(stats.items,6);assert.equal(stats.top10,10.2);
  assert.equal(stats.largest.weight,7);assert.equal(stats.total,10.899999999999999);assert.equal(stats.other,.7);assert.equal(stats.unmatched,1);
  assert.equal(run('etfStatistics(null)'),null);
});
test('weighted overlap is symmetric, not normalized, and excludes cash, shorts and foreign ticker collisions',()=>{
  const run=setup();run(fixtures);
  assert.deepEqual(run('etfOverlap(a,b)'),{weight:4,count:1});
  assert.deepEqual(run('etfOverlap(b,a)'),{weight:4,count:1});
  assert.equal(run('etfOverlap(a,null)'),null);
  assert.deepEqual(run('etfOverlap(a,{holdings:[]})'),{weight:0,count:0});
});
test('full holdings search, sort and type filters retain zero and negative weights without mutating snapshot',()=>{
  const run=setup();run(fixtures);const original=run('a');
  const rows=run("etfFilteredHoldings(a,{type:'nonstock',sort:'weight-asc'})");
  assert.equal(rows[0].weight,-.3);assert.equal(rows.length,2);
  assert.equal(run("etfFilteredHoldings(a,{search:'aaa',sort:'source'})").length,2);
  assert.deepEqual(run('a'),original);
  assert.equal(run('etfWeight(-.001075)'),'-0.001075%');
});
test('comparison retains absent vs missing funds and treats share classes as distinct',()=>{
  const run=setup();run(fixtures);
  const rows=run("etfCompareRows({IGV:a,BUG:b},{symbols:['IGV','BUG'],filter:'shared'})");
  assert.equal(rows.length,2);assert.equal(rows[0].weights.IGV,7);assert.equal(rows[0].weights.BUG,4);
  assert.equal(Object.hasOwn(rows[0].weights,'WCLD'),false);
  assert.equal(run("etfCompareRows({IGV:a},{filter:'shared'})").length,0);
  assert.equal(run("etfCompareRows({IGV:a,BUG:b},{filter:'all',search:'other market'})").length,1);
  const pair=run("etfCompareRows({IGV:a,BUG:b,XSW:{holdings:[{name:'Company A',symbol:'AAA',key:'US:AAA',type:'stock',weight:1},{name:'Only XSW',symbol:'CCC',key:'US:CCC',type:'stock',weight:2}]}},{symbols:['IGV','BUG'],filter:'shared'})");
  assert.equal(pair.length,2);
  assert.equal(pair[0].weights.XSW,1);
  assert.equal(run("etfCompareRows({IGV:a,BUG:b,XSW:{holdings:[{name:'Only XSW',symbol:'CCC',key:'US:CCC',type:'stock',weight:2}]}},{symbols:['IGV','BUG'],filter:'all',search:'ccc'})").length,0);
});

test('ETF holding display and search use market names without rewriting source records or non-security labels',()=>{
  const run=setup();
  run(`var names={holdings:[
    {name:'Bank of Beijing Co., Ltd.',symbol:'601169.SS',key:'CN:601169.SS',type:'stock',weight:4,source_row:1},
    {name:'Tencent Holdings',symbol:'0700',key:'HK:0700',type:'stock',weight:3,source_row:2},
    {name:'美光科技',symbol:'MU',key:'US:MU',type:'stock',weight:2,source_row:3},
    {name:'Cash collateral',symbol:'MU',key:'US:MU',type:'cash',weight:1,source_row:4},
    {name:'Unknown holding',symbol:'0700',key:'',type:'stock',weight:1,source_row:5}
  ]}`);
  const original=run('names');
  assert.deepEqual(run('names.holdings.map(etfHoldingName)'),['北京银行','腾讯控股','Micron Technology, Inc.','Cash collateral','Unknown holding']);
  for (const name of ['北京银行','腾讯控股','Micron','Bank of Beijing','美光科技']) {
    assert.equal(run(`etfFilteredHoldings(names,{search:${JSON.stringify(name)}}).length`),1);
    assert.equal(run(`etfCompareRows({IGV:names},{filter:'all',search:${JSON.stringify(name)}}).length`),1);
  }
  assert.deepEqual(run('names'),original);
});
test('research navigation owns ETF comparison and retains keyboard-native controls and export',()=>{
  const html=readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/index.html'),'utf8');
  const market=html.match(/<details[^>]*id="nav-market"[\s\S]*?<\/details>/)[0];
  const research=html.match(/<details[^>]*id="nav-research"[\s\S]*?<\/details>/)[0];
  assert.match(research,/data-tab="etf">ETF 对比/);
  assert.doesNotMatch(market,/data-tab="etf"/);
  assert.equal((html.match(/data-tab="etf"/g)||[]).length,1);
  for (const id of ['etf-holding-sort','etf-holding-type','etf-overlap-filter','etf-import-file','etf-holdings-export'])assert.match(html,new RegExp(`id="${id}"`));
  assert.match(html,/id="etf-comparison"[^>]*tabindex="0"/);
});

test('ETF navigation selects research group on desktop/mobile and other research keeps its group',()=>{
  const source=readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/app.js'),'utf8');
  const code=source.slice(source.indexOf('function setView('),source.indexOf('\nfunction showToast('));
  function node(dataset={}) {
    const classes=new Set(), attributes={};
    return {dataset,attributes,open:false,classList:{toggle(k,on){if(on)classes.add(k);else classes.delete(k);},contains:k=>classes.has(k)},setAttribute(k,v){attributes[k]=v;},removeAttribute(k){delete attributes[k];},querySelector(selector){return selector==='summary'?this.summary:null;}};
  }
  for(const width of [1440,390]) {
    const ids=new Map(),etf=node({tab:'etf'}),cards=node({tab:'cards'}),view=node({view:'research'}),top=node();
    for(const id of ['nav-market','nav-research','nav-backtest','indices-caption','page-title','page-eyebrow'])ids.set(id,node());
    for(const id of ['nav-market','nav-research','nav-backtest'])ids.get(id).summary=node();
    const rendered=[];
    const context=vm.createContext({state:{},sharedBookId:null,researchState:{tab:'etf'},window:{innerWidth:width},
      renderDashboardView:(data,options)=>rendered.push({data,options}),
      document:{getElementById:id=>ids.get(id),querySelector:selector=>selector==='.topbar'?top:view,
        querySelectorAll:selector=>selector==='.view'?[view]:selector==='.nav-item'?[etf,cards]:[]}});
    vm.runInContext(code,context);
    vm.runInContext('setView("research",{refresh:false})',context);
    assert.equal(ids.get('nav-market').summary.classList.contains('has-current'),false);
    assert.equal(ids.get('nav-market').open,false);
    assert.equal(ids.get('nav-research').summary.classList.contains('has-current'),true);
    assert.equal(ids.get('nav-research').open,width>760);
    assert.equal(ids.get('page-title').textContent,'ETF 对比');
    assert.equal(etf.attributes['aria-current'],'page');
    vm.runInContext('researchState.tab="cards";setView("research",{refresh:false})',context);
    assert.equal(ids.get('nav-market').summary.classList.contains('has-current'),false);
    assert.equal(ids.get('nav-research').summary.classList.contains('has-current'),true);
    assert.equal(ids.get('page-title').textContent,'研究复盘');
    assert.equal(etf.attributes['aria-current'],undefined);
    assert.equal(rendered.length,2);
    assert.ok(rendered.every(call=>call.options.force===true));
  }
});

test('ETF click binding and saved-tab restoration include market navigation',()=>{
  const research=readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/research.js'),'utf8');
  const startup=readFileSync(resolve(__dirname,'../src/quant_news_monitor/ui/startup_memory.js'),'utf8');
  assert.match(research,/#market-nav \[data-tab\][^\n]+addEventListener\("click"/);
  assert.match(startup,/#market-nav \[data-tab\][^\n]+researchState.tab = tab/);
});
