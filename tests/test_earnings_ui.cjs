const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function setup(api = async () => fixture()) {
  class Element {
    constructor(tag='div') {this.tag=tag;this.children=[];this.value='';this.checked=false;this.attrs={};this.dataset={};this.classList={toggle(){},add(){}};}
    append(...nodes){this.children.push(...nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    setAttribute(key,value){this.attrs[key]=value;}
    addEventListener(){}
    get text(){return (this.textContent || '') + this.children.map(n=>n.text || '').join(' ');}
  }
  const ids = new Map();
  const get = id => {if(!ids.has(id))ids.set(id,new Element());return ids.get(id);};
  get('earnings-days').value='30';get('earnings-scope').value='liquid';get('earnings-sort').value='date';
  const context=vm.createContext({URLSearchParams, Date, console, api, researchState:{tab:'earnings'}, researchEl:get,
    el:(tag, cls, text)=>{const e=new Element(tag);e.className=cls;e.textContent=text;return e;},
    instrumentBriefNode:item=>{const e=new Element();e.textContent=`业务描述 ${item.symbol}`;return e;},
    researchNumber:(n,d=2)=>n==null?'--':Number(n).toFixed(d),researchDate:n=>n || '--',
    researchField:(parent,label,value)=>{const node=new Element();node.textContent=label+' '+value;parent.append(node);},
    researchLink:(parent,label,url)=>{const node=new Element('a');node.textContent=label;node.href=url;parent.append(node);},
    document:{addEventListener(){}}, window:{setTimeout,clearTimeout}, refreshResearch(){}});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/earnings.js'),'utf8'),context);
  return {run:code=>vm.runInContext(code,context),get};
}

function fixture() {
  return {items:[{symbol:'MU',name:'<img src=x onerror=alert(1)>',earnings_date:'2026-10-08',days_until:1,
    session:'after_close',date_status:'estimated',dollar_volume:0,average_dollar_volume:null,eps_forecast:0,
    fiscal_quarter:'Sep/2026',held:true,sources:[{name:'Nasdaq',date:'2026-10-08',url:'https://www.nasdaq.com/market-activity/earnings?date=2026-10-08'},
      {name:'bad',url:'javascript:alert(1)'}]}],total:1,offset:0,limit:100,today:'2026-10-07',
    coverage:{companies:5709,liquid_popular:1010,unknown_dates:5},runtime:{collected_at:'2026-10-07T12:00:00Z',stale:false,warnings:[]}};
}

test('filters and export preserve scope, search and unknown option, not page',()=>{
  const {run,get}=setup();get('earnings-search').value=' Micron ';get('earnings-unknown').checked=true;
  run('earningsState.offset=100');
  assert.match(run('earningsParams().toString()'),/search=Micron/);
  assert.match(run('earningsParams().toString()'),/offset=100/);
  assert.doesNotMatch(run('earningsParams(false).toString()'),/offset=/);
  assert.match(run('earningsParams().toString()'),/include_unknown=1/);
});

test('missing turnover is not zero and genuine zero EPS is visible',async()=>{
  const {run,get}=setup();await run('refreshEarnings()');
  assert.equal(run('earningsMoney(null)'),'--');
  assert.equal(run('earningsMoney(0)'),'$0 万');
  assert.match(get('earnings-table').text,/EPS 预期 \$0.00/);
  assert.match(get('earnings-table').text,/业务描述 MU/);
  assert.match(get('earnings-table').text,/盘后/);
});

test('untrusted company text never becomes HTML and source links are allowlisted',async()=>{
  const {run,get}=setup();await run('refreshEarnings()');
  const all=[];const walk=node=>{all.push(node);node.children.forEach(walk);};walk(get('earnings-table'));
  assert.ok(all.some(node=>node.textContent==='<img src=x onerror=alert(1)>'));
  assert.equal(all.filter(node=>node.tag==='a').length,1);
  assert.ok(all.every(node=>node.innerHTML===undefined));
});

test('unchanged poll retains table DOM and focus target',async()=>{
  const {run,get}=setup();await run('refreshEarnings()');const table=get('earnings-table').children[0];
  await run('refreshEarnings()');assert.equal(get('earnings-table').children[0],table);
});

test('failed read retains previous data and states failure',async()=>{
  let fail=false;const {run,get}=setup(async()=>{if(fail)throw Error('offline');return fixture();});
  await run('refreshEarnings()');fail=true;await run('refreshEarnings()');
  assert.match(get('earnings-table').text,/MU/);assert.match(get('earnings-status').textContent,/offline/);
});

test('slow obsolete responses cannot overwrite a changed filter',async()=>{
  const pending=[];const {run,get}=setup(()=>new Promise(resolve=>pending.push(resolve)));
  const first=run('refreshEarnings()');get('earnings-search').value='NVDA';const second=run('refreshEarnings()');
  const fresh=fixture();fresh.items[0].symbol='NVDA';pending[1](fresh);await second;
  pending[0](fixture());await first;
  assert.equal(run('earningsState.data.items[0].symbol'),'NVDA');
  assert.equal(get('earnings-search').value,'NVDA');
});

test('duplicate reads and 5-second research poll do not hammer sources',async()=>{
  let count=0;const {run}=setup(async()=>{count++;return fixture();});
  await run('refreshEarnings()');await run('refreshEarnings({silent:true})');assert.equal(count,1);
});

test('source update really posts and empty state is explicit',async()=>{
  const calls=[];const {run,get}=setup(async(url,options)=>{calls.push([url,options]);return options?{accepted:true}:fixture();});
  await run('refreshEarningsSource()');assert.equal(calls[0][0],'/api/research/earnings/refresh');assert.equal(calls[0][1].method,'POST');
  run('earningsState.data.items=[];earningsState.data.total=0;renderEarnings()');assert.match(get('earnings-table').text,/当前条件下暂无/);
});

function financials(){return {items:[{symbol:'MU',company:'Micron',status:'available',data_as_of:'2025-08-31',collected_at:'2026-10-01',
  metrics:{profit:{label:'Net income',value:0,unit:'USD',start:'2024-09-01',end:'2025-08-31',filed:'2025-10-01',growth_pct:null}}},
  {symbol:'NVDA',company:'NVIDIA',status:'waiting',metrics:{}}],runtime:{enabled:true,coverage:{total:2,available:1,waiting:1},interval_seconds:21600}};}

test('financial center links exact company, preserves zero and never substitutes another company for missing reports',async()=>{
  const {run,get}=setup(async url=>url==='/api/fundamentals'?financials():fixture());
  await run('refreshEarningsCenter()');assert.equal(run('earningsState.selectedSymbol'),'MU');
  assert.match(get('fundamental-records').text,/年度报告期 2025-08-31/);assert.match(get('fundamental-records').text,/Net income 0.00 USD/);
  run('selectEarningsCompany("ZZZZ")');assert.match(get('fundamental-records').text,/ZZZZ 尚无/);assert.doesNotMatch(get('fundamental-records').text,/Net income|Micron/);
  run('selectEarningsCompany("NVDA")');assert.match(get('fundamental-records').text,/待采集/);assert.doesNotMatch(get('fundamental-records').text,/Net income/);
  run('selectEarningsCompany("../MU")');assert.equal(run('earningsState.selectedSymbol'),'NVDA');
});

test('calendar and financial failures are isolated and previous matching reports remain visible',async()=>{
  let fail='';const {run,get}=setup(async url=>{if(url.includes(fail)&&fail)throw Error('offline');return url==='/api/fundamentals'?financials():fixture();});
  await run('refreshEarningsCenter()');fail='fundamentals';await run('refreshEarningsCenter()');
  assert.match(get('fundamental-status').textContent,/offline/);assert.match(get('fundamental-records').text,/Micron/);
  assert.doesNotMatch(get('earnings-status').textContent,/offline/);
  fail='/api/research/earnings';await run('refreshEarningsCenter()');assert.match(get('earnings-status').textContent,/offline/);
  assert.doesNotMatch(get('fundamental-status').textContent,/offline/);assert.match(get('fundamental-records').text,/Micron/);
});

test('late financial responses respect a new selection and duplicate center reads share requests',async()=>{
  const pending=[],calls=[];const {run,get}=setup(url=>{calls.push(url);return new Promise(resolve=>pending.push({url,resolve}));});
  const first=run('refreshEarningsCenter()'),second=run('refreshEarningsCenter()');assert.equal(calls.length,2);
  run('selectEarningsCompany("NVDA")');for(const item of pending)item.resolve(item.url==='/api/fundamentals'?financials():fixture());
  await Promise.all([first,second]);assert.equal(run('earningsState.selectedSymbol'),'NVDA');
  assert.match(get('fundamental-records').text,/NVIDIA/);assert.doesNotMatch(get('fundamental-records').text,/Micron/);
  await run('refreshEarningsCenter({silent:true})');assert.equal(calls.length,2);
});
