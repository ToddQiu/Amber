const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
function fixture(file) {
  const elements = new Map();
  const context = vm.createContext({URL, URLSearchParams, Date, console, clearTimeout, window:{},
    document:{addEventListener(){}, querySelectorAll(){return [];}, getElementById(id){
      if(!elements.has(id)) elements.set(id,{value:'',textContent:'',dataset:{},setAttribute(){},getAttribute(){return null;},focus(){}});
      return elements.get(id);
    }}});
  const run = code => vm.runInContext(code,context);
  run(fs.readFileSync(`src/quant_news_monitor/ui/${file}`,'utf8'));
  return {context,elements,run};
}
test('index selection follows saved order, explicit empty is not replaced by defaults',()=>{
  const {run}=fixture('indices.js');
  assert.equal(run('selectedIndices().length'),5);
  run('indicesState.data={catalog:[{id:"dow",symbol:"^DJI"},{id:"sox",symbol:"^SOX"}],selected_ids:["sox","dow"]}');
  assert.equal(run('selectedIndices().map(d=>d.symbol).join()'),'^SOX,^DJI');
  run('indicesState.data.selected_ids=[]');assert.equal(run('selectedIndices().length'),0);
});
test('late index GET cannot overwrite newly edited selection',async()=>{
  const {run,context}=fixture('indices.js');let resolve;
  context.api=()=>new Promise(r=>{resolve=r;});
  run('renderIndices=()=>{}');
  const pending=run('refreshIndices()');await Promise.resolve();
  run('++indicesState.revision;indicesState.data={schema_version:1,quotes:[],selected_ids:["dow"]}');
  resolve({schema_version:1,quotes:[],selected_ids:['star50']});await pending;
  assert.equal(run('indicesState.data.selected_ids.join()'),'dow');
});
test('index network error retains values and marks cache stale instead of fabricating zeros',async()=>{
  const {run,context}=fixture('indices.js');context.api=async()=>{throw Error('offline');};
  run('renderIndices=()=>{};indicesState.data={schema_version:1,quotes:[{price:123,quote_time:"2026-10-24T00:00:00Z"}]}');
  await run('refreshIndices()');assert.equal(run('indicesState.data.quotes[0].price'),123);
  assert.equal(run('indicesState.data.quotes[0].restored_from_cache'),true);
  assert.equal(run('indexNumber(null)'),'--');assert.equal(run('indexNumber(NaN)'),'--');
});

test('stale index cards omit redundant warnings while retaining quote age and missing-price errors',()=>{
  const {run,context}=fixture('indices.js');
  context.el=(tag,className='',textContent='')=>({tag,className,textContent,dataset:{},children:[],
    setAttribute(){},addEventListener(){},append(...children){this.children.push(...children);}});
  context.minuteChartButton=()=>context.el('button','asset-chart-button','分时图');
  const all=node=>[node,...node.children.flatMap(all)];
  for(const marker of ['status:"stale"','status:"available",cached:true','status:"available",restored_from_cache:true']){
    const card=run(`indexCard(indicesDefinitions[0],{${marker},price:123,quote_time:"2026-10-24T00:00:00Z",error:"offline"})`);
    const nodes=all(card);
    assert.equal(nodes.some(n=>n.className.startsWith('index-status')),false);
    assert.match(nodes.find(n=>n.className==='index-value').title,/上次报价时间 · 上海/);
    assert.match(nodes.find(n=>n.className==='index-value').title,/来源暂不可用，等待重试/);
    assert.equal(nodes.some(n=>n.className==='index-error'&&n.textContent==='来源暂不可用，等待重试。'),true);
    assert.ok(nodes.some(n=>n.className==='index-number'&&n.textContent==='--'));
  }
  const missing=all(run('indexCard(indicesDefinitions[0],{status:"unavailable",error:"offline"})'));
  assert.ok(missing.some(n=>n.className==='index-error'&&n.textContent==='来源暂不可用，等待重试。'));
  for(const status of ['waiting','unavailable','delayed','closed','break','available']){
    const nodes=all(run(`indexCard(indicesDefinitions[0],{status:${JSON.stringify(status)}})`));
    assert.ok(nodes.some(n=>n.className===`index-status index-status-${status}`));
  }
});
test('ETF add merges a pending bulk edit and invokes existing analysis loader',async()=>{
  const {run,context,elements}=fixture('research.js');
  run('researchEl("etf-symbols").value="SPY, QQQ";researchEl("etf-add-symbol").value="soxx";changeEtfSelection=async()=>{globalThis.loaded=researchEl("etf-symbols").value}');
  context.event={preventDefault(){}};await run('addEtfSelection(event)');
  assert.equal(context.loaded,'SPY, QQQ, SOXX');assert.equal(elements.get('etf-add-symbol').value,'');
  assert.equal(elements.get('etf-add-status').hidden,true);
  assert.equal(elements.get('etf-add-status').textContent,'');
});
test('ETF add duplicate, malformed and limit failures leave selection unchanged',async()=>{
  const {run,context,elements}=fixture('research.js');
  context.event={preventDefault(){}};run('changeEtfSelection=async()=>{throw Error("must not run")}');
  for(const [current,add] of [['SPY,QQQ','spy'],['SPY','../BAD'],['A,B,C,D,E,F','G'],['SPY','QQQ SOXX']]){
    run(`researchEl("etf-symbols").value=${JSON.stringify(current)};researchEl("etf-add-symbol").value=${JSON.stringify(add)}`);
    await run('addEtfSelection(event)');assert.equal(elements.get('etf-symbols').value,current);
    assert.ok(elements.get('etf-add-status').textContent);
    assert.equal(elements.get('etf-add-status').hidden,false);
  }
});

test('ETF controls omit duplicate tags and expose an accessible icon-only add button',()=>{
  const html=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8');
  const form=html.split('id="etf-add-form"')[1].split('</form>')[0];
  assert.match(form,/<button class="icon-button"[^>]*aria-label="添加 ETF"[^>]*data-ui-icon="plus"><\/button>/);
  assert.match(form,/id="etf-add-status"[^>]*hidden/);
  assert.doesNotMatch(html,/id="etf-selection-list"|class="etf-heading"/);
  assert.match(html,/id="etf-symbols"/);
});
test('research tab consolidation retains both panels, exports, and accessible entry points',()=>{
  const html=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8');
  const nav=html.split('id="research-tabs"')[1].split('</div>')[0];
  assert.doesNotMatch(nav,/data-tab="(?:inputs|forecasts|stats)"/);
  const backtestNav=html.split('id="backtest-tabs"')[1].split('</div>')[0];
  assert.match(backtestNav,/来源与验证/);assert.match(backtestNav,/data-tab="forecasts"/);assert.doesNotMatch(backtestNav,/data-tab="stats"/);
  for(const id of ['research-inputs-panel','research-stats-panel','research-export','etf-add-form','strategy-new','strategy-comparison','research-evidence-views'])assert.ok(html.includes(`id="${id}"`),id);
  assert.match(html,/先记录，后验证/);assert.match(html,/信号分数不是上涨概率/);
});
