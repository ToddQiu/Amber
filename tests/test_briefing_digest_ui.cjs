const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');

function setup(){
  class Element{
    constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.events={};this.attributes={};this.className='';this.textContent='';this.hidden=false;
      this.classList={add:value=>this.className+=' '+value,remove:value=>this.className=this.className.split(' ').filter(x=>x!==value).join(' ')};}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this.children=[...children];}
    setAttribute(name,value){this.attributes[name]=String(value);}
    getAttribute(name){return this.attributes[name];}
    addEventListener(name,fn){this.events[name]=fn;}
  }
  const context=vm.createContext({window:{},document:{createElement:tag=>new Element(tag)},URL,URLSearchParams,Date,Intl});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/briefing_deck.js','utf8'),context);
  const body=new Element('div'),archive=new Element('p');archive.textContent='完整资料结尾、反向证据与原始来源';body.append(archive);
  const all=root=>[root,...root.children.flatMap(all)];
  const byClass=cls=>all(body).filter(n=>n.className.split(' ').includes(cls));
  const button=label=>all(body).find(n=>n.tag==='button'&&n.textContent===label);
  return {body,archive,all,byClass,button,api:context.window.BriefingDeck};
}
const digest={version:2,title:'综合早报',kind:'morning',session_date:'2026-11-29',generated_at:'2026-11-29T00:30:00Z',
  market_title:'隔夜行情',market_note:'休市 · 最近交易日 2026-11-27',headline:'纳斯达克（+1.25%）',
  markets:[{name:'纳斯达克',value:'22,000.00',change:'（+1.25%）',meta:'11/27 · Yahoo',url:'https://example.test/quote'}],
  assets:[{name:'WTI 参考',value:'83.00 USD/桶',change:'',meta:'11/29 08:29 · xyz:CL'}],
  metrics:[{label:'休市情绪',value:'59.3',detail:'中性',meta:'数据时间 11/29 08:29'},{label:'CNN',value:'10.0',detail:'极度恐惧',meta:'数据时间 11/28'}],
  events:[{title:'央行发布政策',detail:'银行行业变化待核对',meta:'11/29 07:00 · 公告',url:'https://example.test/news'}],
  watchpoints:[{title:'观察经济数据',detail:'核对公布值',meta:''}],portfolios:[],sectors:[]};
const record={id:'one',report:{},digest,pdf:{status:'ready'}};
test('light digest combines drivers and focus into two pages while full material stays separate',()=>{
  const h=setup();h.api.mount(h.body,record);
  assert.equal(h.byClass('briefing-slide').length,2);
  const first=h.byClass('briefing-slide')[0];assert.equal(first.getAttribute('aria-label'),'隔夜行情');
  const content=h.all(first).map(n=>n.textContent).join(' ');
  for(const text of ['纳斯达克','22,000.00','（+1.25%）','59.3','2026-11-27'])assert.ok(content.includes(text),text);
  assert.equal(h.byClass('briefing-deck-archive')[0].hidden,true);
  assert.equal(h.byClass('briefing-deck-archive')[0].children[0],h.archive);
  h.button('下一页').events.click();assert.equal(h.body.dataset.deckIndex,'1');
  h.button('详细资料').events.click();assert.equal(h.byClass('briefing-deck-stage')[0].hidden,true);assert.equal(h.byClass('briefing-deck-archive')[0].hidden,false);
  h.button('返回行情速读').events.click();assert.equal(h.byClass('briefing-deck-stage')[0].hidden,false);assert.equal(h.body.dataset.deckIndex,'1');
  h.button('连续阅读').events.click();assert.ok(h.byClass('briefing-slide').every(n=>!n.hidden));
});
test('more than six focus items creates the third page, with no empty watchpoint column',()=>{
  const row={title:'有内容的关注',detail:'已存档分析'};
  const h=setup();h.api.mount(h.body,{...record,digest:{...digest,watchpoints:[],sectors:Array(4).fill(row),portfolios:Array(3).fill(row)}});
  assert.equal(h.byClass('briefing-slide').length,3);
  const focus=h.byClass('briefing-digest-focus')[0];assert.equal(focus.children.length,2);
  assert.ok(h.all(focus.children[0]).some(n=>n.textContent==='行业强弱'));assert.ok(h.all(focus.children[1]).some(n=>n.textContent==='组合表现'));
});
test('no empty focus slide; legacy reports keep their complete readable DOM',()=>{
  const h=setup();h.api.mount(h.body,{...record,digest:{...digest,watchpoints:[]}});assert.equal(h.byClass('briefing-slide').length,2);
  const legacy=setup();legacy.api.mount(legacy.body,{id:'legacy',report:{}});assert.equal(legacy.body.children[0],legacy.archive);assert.equal(legacy.byClass('briefing-slide').length,0);
});
test('reverse reasoning remains on page two with alternatives and verification, and light focus shares the sidebar',()=>{
  const h=setup();h.api.mount(h.body,{...record,digest:{...digest,reasoning:[{title:'指数上涨但成交缩量',inference:'可能是估值修复，尚未确认盈利变化',alternative:'也可能是空头回补',validation:'核对随后成交与盈利预期',meta:'冻结来源 11/27',url:'https://example.test/evidence'}],reviews:[{title:'已完成验证',detail:'次日表现与此前方向相反',meta:'11/28'}]}});
  assert.equal(h.byClass('briefing-slide').length,2);
  const second=h.byClass('briefing-slide')[1],text=h.all(second).map(n=>n.textContent).join(' ');
  for(const value of ['行情反推','指数上涨但成交缩量','估值修复','空头回补','核对随后成交','历史反推验证','方向相反'])assert.ok(text.includes(value),value);
  assert.ok(h.byClass('briefing-digest-sidebar')[0].children.some(n=>n.className.includes('briefing-digest-events')));
});
test('reasoning with more than two focus items uses exactly three pages including completed reviews',()=>{
  const h=setup(),row={title:'已完成验证',detail:'已观察到相对涨跌'};
  h.api.mount(h.body,{...record,digest:{...digest,reasoning:[{title:'价格变化',inference:'原因推断'}],reviews:[row,row]}});
  assert.equal(h.byClass('briefing-slide').length,3);
  const third=h.byClass('briefing-slide')[2];assert.ok(h.all(third).some(n=>n.textContent==='历史反推验证'));
});

test('one or two reasoning chains fit sector cards below with remaining focus in the sidebar',()=>{
  const row={title:'银行领涨',detail:'已核实的行业表现'},h=setup();
  h.api.mount(h.body,{...record,digest:{...digest,reasoning:[{title:'估值变化',inference:'待后续确认'},{title:'成交变化',inference:'量能尚未跟随'}],sectors:Array(4).fill(row),portfolios:[row]}});
  assert.equal(h.byClass('briefing-slide').length,2);
  assert.equal(h.byClass('briefing-digest-inline-sectors').length,1);
  const sidebar=h.byClass('briefing-digest-sidebar')[0];
  assert.ok(!h.all(sidebar).some(n=>n.textContent==='行业强弱'));
  assert.ok(h.all(sidebar).some(n=>n.textContent==='组合表现'));
  const full=setup();full.api.mount(full.body,{...record,digest:{...digest,reasoning:Array(3).fill({title:'完整反推',inference:'保留关键事实'}),sectors:Array(4).fill(row)}});
  assert.equal(full.byClass('briefing-slide').length,3);
});
test('compact links and titles cannot execute input, and preview opens with market figures',()=>{
  const h=setup(),bad={...digest,events:[{title:'<img src=x>',detail:'literal',url:'javascript:alert(1)'}]};h.api.mount(h.body,{...record,digest:bad});
  const nodes=h.all(h.body);assert.ok(nodes.some(n=>n.textContent==='<img src=x>'));assert.ok(!nodes.some(n=>n.tag==='img'||n.href?.startsWith('javascript:')));
  const preview=h.api.preview(digest),text=h.all(preview).map(n=>n.textContent).join(' ');assert.ok(text.indexOf('22,000.00')<text.indexOf('59.3'));
});
