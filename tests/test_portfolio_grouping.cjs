const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
function setup() {
  const context = vm.createContext({URLSearchParams, AbortController,
    window: {setTimeout, clearTimeout}, localStorage: {getItem() {return null;}},
    document: {addEventListener() {}}});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8'), context);
  return context;
}
test('multi-strategy holdings remain single positions and totals never duplicate', () => {
  const c = setup();
  const holdings = [{symbol:'A',quantity:1800,plan:{strategy:'回购注销高股息；破净股真金'}},
    {symbol:'B',quantity:1000,plan:{strategy:'回购注销高股息'}}];
  const groups = c.groupPortfolioPositions(holdings,'strategy');
  assert.equal(groups.length,2);
  assert.equal(groups.flatMap(g=>g.positions).length,2);
  assert.equal(groups.flatMap(g=>g.positions).reduce((n,p)=>n+p.quantity,0),2800);
  assert.ok(groups.some(g=>g.name.includes('回购注销高股息')&&g.name.includes('破净股真金')));
});
test('industry grouping uses explicit edits and workbook industry, preserving requested sort order', () => {
  const c = setup();
  const holdings = [{symbol:'A',plan:{sector:'保险'},industry:'旧分类'},
    {symbol:'B',industry:'Industrial Machinery',whitelist_source:{profile:{industry:'保险'}}},
    {symbol:'C',industry:'银行'}];
  const groups = c.groupPortfolioPositions(holdings,'industry');
  assert.equal(groups.length,2);
  assert.equal(groups.find(g=>g.name==='保险').positions.map(x=>x.symbol).join(','),'A,B');
});
test('unclassified positions stay visible; none mode and empty results are supported', () => {
  const c = setup();
  const holdings=[{symbol:'A',plan:{strategy:'实盘持仓'}},{symbol:'B'}];
  assert.equal(c.groupPortfolioPositions(holdings,'strategy')[0].name,'其他实盘');
  assert.equal(c.groupPortfolioPositions(holdings,'industry')[0].name,'待分类');
  assert.equal(c.groupPortfolioPositions(holdings,'none')[0].positions,holdings);
  assert.equal(c.groupPortfolioPositions([],'industry').length,0);
});
test('real Wenzhou classification keeps every position and original cost exactly once', () => {
  const c=setup();
  const data=JSON.parse(fs.readFileSync('artifacts/wenzhou-single-book-20261127/preview.json','utf8'));
  const holdings=data.books.find(b=>b.name==='温州实盘').positions;
  for(const mode of ['none','strategy','industry']) {
    const flat=c.groupPortfolioPositions(holdings,mode).flatMap(g=>g.positions);
    assert.equal(flat.length,31);
    assert.equal(new Set(flat.map(p=>p.market+':'+p.symbol)).size,31);
    assert.equal(flat.reduce((n,p)=>n+p.quantity,0),holdings.reduce((n,p)=>n+p.quantity,0));
  }
});

test('Wenzhou statement assets share the other-actual group without merging their identities', () => {
  const c=setup();
  const data=JSON.parse(fs.readFileSync('artifacts/wenzhou-single-book-20261127/preview.json','utf8'));
  const holdings=data.books.find(b=>b.name==='温州实盘').positions;
  const records=[{id:'receivable:0',record_type:'receivable',name:'GC007',symbol:'204007.SS',quantity:15000},
    {id:'unresolved:0',record_type:'unresolved',name:'黄金9999',broker_code:'GC007',symbol:null,quantity:5900}];
  const combined=[...holdings,...records], groups=c.groupPortfolioPositions(combined,'strategy');
  const other=groups.find(g=>g.name==='其他实盘');
  assert.equal(other.positions.length,12);
  assert.equal(groups.flatMap(g=>g.positions).length,33);
  assert.equal(other.positions.filter(p=>p.record_type).map(p=>p.id).join(','),'receivable:0,unresolved:0');
  const byIndustry=c.groupPortfolioPositions(records,'industry');
  assert.ok(byIndustry.some(g=>g.name==='现金管理'));
  assert.ok(byIndustry.some(g=>g.name==='贵金属'));
  assert.equal(c.groupPortfolioPositions(combined,'none')[0].positions.length,33);
  assert.equal(holdings.length,31);
});
