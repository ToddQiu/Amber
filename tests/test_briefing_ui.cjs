const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm');

function setup({api=async()=>({}),reportApi}={}){
  class Node{
    constructor(tag='div',className='',textContent=''){Object.assign(this,{tag,className,textContent,children:[],dataset:{},events:{},value:'',disabled:false});this.classList={toggle(){}};}
    get textContent(){return this._textContent || '';}
    set textContent(value){this._textContent=String(value);this.children=[];}
    append(...children){this.children.push(...children.map(asNode));} prepend(...children){this.children.unshift(...children.map(asNode));}
    replaceChildren(...children){this.children=children.map(asNode);}
    setAttribute(name,value){this[name]=String(value);} removeAttribute(name){delete this[name];} addEventListener(name,fn){this.events[name]=fn;}
    showModal(){this.open=true;} close(){this.open=false;this.events.close?.();}
  }
  const asNode=value=>typeof value==='string'?new Node('#text','',value):value;
  const nodes=new Map(),get=id=>{const added=all(body).find(n=>n.id===id);if(added)return added;if(!nodes.has(id))nodes.set(id,new Node());return nodes.get(id);};
  const all=n=>[n,...n.children.flatMap(all)],body=new Node('body');
  const calls=[];
  get('briefing-settings-form').elements={enabled:{checked:true},auto_export_pdf:{checked:true},morning_time:{value:'08:30'},close_time:{value:'18:00'}};
  get('briefing-settings-form').reportValidity=()=>true;get('briefing-settings-form').querySelector=()=>get('briefing-settings-submit');
  const context=vm.createContext({URL,URLSearchParams,Date,Intl,console,el:(...args)=>new Node(...args),
    api:async(path,options)=>{calls.push({path,options});if(path.startsWith('/api/briefings/report?')){const id=new URL('http://local'+path).searchParams.get('id');return reportApi?reportApi(id):{id,status:'ready',pdf:{status:'not_exported'},report};}return api(path,options);},showToast(){},document:{getElementById:get,querySelectorAll:()=>[],createTextNode:value=>asNode(String(value)),body,visibilityState:'visible'},
    window:{setInterval(){}},state:{currentView:'overview'}});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/briefing.js','utf8'),context);
  return {get,context,all,calls,render:record=>context.window.Briefings.renderReport(record),text:(id='briefing-report-body')=>all(get(id)).map(n=>n.textContent).join(' ')};
}
test('reader opens the selected edition and switches to the full evening report without PDF or changing the home selection',async()=>{
  const reports=['morning','close'].map(kind=>({kind,id:kind,market:'GLOBAL',session_date:'2026-12-28',status:'ready'}));
  const h=setup({api:async()=>({...oldSnapshot,reports}),reportApi:async id=>({id,status:'ready',report:{...report,kind:id,title:id,summary:id+' whole document',reverse_verifications:[
    {symbol:'GS',market:'US',name:'GS',status:'supporting',support_count:1,contrary_count:0,followup_count:0,reference_price:100,price:110,conclusion:'同向业绩报道',evidence:[{kind:'supporting',title:'业绩超预期'}]},
    {symbol:'SKYA',market:'US',name:'SkyAI, Inc.',status:'insufficient',support_count:0,contrary_count:0,followup_count:0,reference_price:2.17,price:4.13,conclusion:'采样前同向0条、反向0条，采样后0条。现有信息不足以解释本次行情。',evidence:[]},
  ],reverse_verifications_derived:true}})});
  h.context.verificationBody=row=>h.context.el('p','',row.conclusion);
  h.context.setView=view=>{h.context.state.currentView=view;if(view==='briefings')h.context.window.Briefings.openReader()};
  h.context.window.Briefings.init();await flush();
  h.get('briefing-full').events.click();await flush();
  assert.equal(h.context.state.currentView,'briefings');
  assert.match(h.text('reader-body'),/morning whole document/);
  assert.match(h.text('reader-body'),/反推验证.*补算.*同向业绩报道/);
  assert.doesNotMatch(h.text('reader-body'),/SKYA|现有信息不足以解释本次行情/);
  h.get('reader-kind').events.change({target:{value:'close'}});await flush();
  assert.match(h.text('reader-body'),/close whole document/);
  assert.equal(h.get('briefing-kind').value,'morning');
  assert.equal(h.calls.some(x=>/pdf|export/.test(x.path)),false);
});

test('briefing omits reverse verification section when no anomaly can be reverse-verified',()=>{
  const h=setup();
  h.context.verificationBody=row=>h.context.el('p','',row.conclusion);
  h.render({report:{...report,reverse_verifications_derived:true,reverse_verifications:[
    {symbol:'SKYA',market:'US',name:'SkyAI, Inc.',status:'insufficient',support_count:0,contrary_count:0,followup_count:0,reference_price:2.17,price:4.13,conclusion:'现有信息不足以解释本次行情。',evidence:[]},
    {symbol:'AZI',market:'US',name:'Autozi',status:'insufficient',support_count:0,contrary_count:0,followup_count:1,reference_price:0.73,price:1.04,conclusion:'现有信息不足以解释本次行情。',evidence:[{kind:'followup',title:'事后报道'}]},
  ]}});
  assert.doesNotMatch(h.text(),/异动反推验证|SKYA|AZI|现有信息不足以解释本次行情/);
});

const report={title:'港股盘后晚报',market:'HK',kind:'close',session_date:'2026-11-06',generated_at:'2026-11-06T08:20:00Z',window:{start:'2026-11-06T01:30:00Z',end:'2026-11-06T08:15:00Z',timezone:'Asia/Hong_Kong'},summary:'按已核验数据汇总',quotes:[],news:[],focus:[],events:[],earnings:[],sources:[],review:{note:'没有按时完成的早报'},limitations:[]};
test('saved sentiment scores and input times appear in report without consulting live mood',()=>{
  const h=setup();h.context.window.marketMoodData={score:99};
  const sentiment={title:'生成时情绪快照',summary:'锁定 2026-11-06 16:15:00 北京时间',rows:[
    {title:'顶部休市情绪 · 59.3 / 100',detail:'输入数据时间 2026-11-06 16:14:56'},
    {title:'CNN 恐惧与贪婪指数 · 9.67 / 100',detail:'日频 · 数据时间 2026-11-06 07:59:52'}]};
  h.render({report:{...report,sentiment_snapshot:sentiment}});
  for(const value of ['59.3 / 100','9.67 / 100','16:14:56','07:59:52'])assert.ok(h.text().includes(value));
  assert.ok(!h.text().includes('99 / 100'));
});
const narrative={version:1,mode:'model',status:'ready',headline:'当前交易的是收入预期，利润仍待验证',overview:'主线总览测试',
  reasoning:[{phenomenon:'样本现象',hypothesis:'驱动假说',mechanism:'订单到收入再到利润',supporting_refs:['N1'],contrary_refs:['E1'],alternative:'也可能来自估值修复',validation:'观察毛利率和回款'}],
  portfolio:[{target:'HK:0700.HK',implication:'收入敞口传导',watch:'持仓观察',refs:['N1']}],
  watchpoints:[{condition:'经营与价格是否同向',confirms:'支持条件',weakens:'削弱条件',refs:['N1']}],limitations:['全市场资金流未接入'],
  evidence:[{id:'N1',kind:'news',label:'来源公告',as_of:'2026-11-06T02:00:00Z',url:'https://example.test/notice'},
    {id:'E1',kind:'event',label:'<img src=x onerror=alert(1)>',as_of:'2026-11-06T03:00:00Z',url:'javascript:alert(1)'}]};

test('briefing Skill opens its own morning and close editor and reuses it',()=>{
  const h=setup();let options,created=0,opened=0;
  h.context.window.createAnalysisSkillEditor=value=>{options=value;created++;return ()=>opened++;};
  h.context.window.Briefings.init();
  h.get('briefing-skills').events.click({currentTarget:h.get('briefing-skills')});
  h.get('briefing-skills').events.click({currentTarget:h.get('briefing-skills')});
  assert.equal(created,1);assert.equal(opened,2);
  assert.equal(options.endpoint,'/api/briefing-skills');
  assert.deepEqual(Array.from(options.sections,row=>row[0]),['morning','close']);
});

test('narrative precedes factual appendix and all causal fields remain readable plain text',()=>{
  const h=setup();h.render({report:{...report,narrative}});
  const content=h.text(),nodes=h.all(h.get('briefing-report-body'));
  for(const expected of ['主线总览测试','驱动假说','样本现象','订单到收入再到利润','也可能来自估值修复','观察毛利率和回款','收入敞口传导','持仓观察','支持条件','削弱条件','全市场资金流未接入','[N1]','[E1]'])assert.ok(content.includes(expected),expected);
  assert.ok(content.indexOf('主线总览测试')<content.indexOf('附录：行情'));
  assert.ok(nodes.some(n=>n.href==='https://example.test/notice'));
  assert.ok(nodes.some(n=>n.tag==='sup'&&h.all(n).some(child=>child.textContent==='[N1]')));
  assert.ok(!nodes.some(n=>n.tag==='img'||n.href?.startsWith('javascript:')));
  assert.match(content,/<img src=x onerror=alert\(1\)>/);
});

test('preview prioritizes narrative over count summary while retaining bounded panel and evidence',async()=>{
  const h=setup({api:async()=>oldSnapshot,reportApi:async id=>({id,status:'ready',report:{...report,narrative:{...narrative,mode:'evidence_rules',status:'limited'}}})});
  h.context.window.Briefings.init();await flush();
  const content=h.text('briefing-preview');
  assert.match(content,/当前交易的是收入预期/);assert.match(content,/主线总览测试/);assert.match(content,/有限证据归纳/);
  assert.match(content,/订单到收入再到利润/);assert.match(content,/经营与价格是否同向/);
  assert.ok(!content.includes(report.summary));assert.match(h.text('briefing-evidence-body'),/全市场资金流未接入/);
  const css=fs.readFileSync('src/quant_news_monitor/ui/briefing.css','utf8');
  assert.match(css,/\.briefing-preview\s*\{[^}]*overflow-y:\s*auto/);
  assert.match(css,/\.briefing-preview-narrative\s*\{[^}]*display:\s*block/);
});

test('partial status opens and closes the selected edition’s data gaps',async()=>{
  const selected={id:'partial-morning',market:'GLOBAL',kind:'morning',session_date:'2026-11-30',status:'partial'};
  const h=setup({api:async()=>({...oldSnapshot,reports:[selected]}),reportApi:async id=>({...selected,id,
    report:{...report,data_gaps:[{item:'港股市场新闻',reason:'来源返回 HTTP 403'}]}})});
  h.context.window.Briefings.init();await flush();
  const panel=h.get('briefing-data-gaps');
  const button=h.get('briefing-latest-title').children.find(n=>n.tag==='button');
  assert.equal(button.textContent,'部分数据缺失');assert.equal(panel.hidden,true);
  button.events.click();
  assert.equal(button['aria-expanded'],'true'); assert.equal(panel.hidden,false);
  assert.match(h.text('briefing-data-gaps'),/港股市场新闻.*HTTP 403/);
  button.events.click();assert.equal(panel.hidden,true);
});

test('frozen quotes retain their actual session date, missing values stay missing and gains/losses use distinct classes',()=>{
  const h=setup();h.render({report:{...report,quotes:[
    {name:'甲',symbol:'0001.HK',session_date:'2026-11-06',close:101,change_pct:1,currency:'HKD',source:'Yahoo',source_url:'https://finance.yahoo.com/',status:'ready'},
    {name:'乙',symbol:'0002.HK',session_date:'2026-11-06',close:98,change_pct:-2,status:'ready'},
    {name:'丙',symbol:'0003.HK',close:null,change_pct:null,status:'unavailable',reason:'来源尚未更新至收盘'}]}});
  const nodes=h.all(h.get('briefing-report-body'));
  assert.ok(nodes.some(n=>n.className==='positive'&&n.textContent==='+1.00%'));
  assert.ok(nodes.some(n=>n.className==='negative'&&n.textContent==='-2.00%'));
  assert.match(h.text(),/2026-11-06/);assert.match(h.text(),/来源尚未更新至收盘/);
  assert.ok(!h.text().includes('0.00%'));
});
test('news remains plain text, unsafe source URLs cannot become links, and missing evidence stays unknown',()=>{
  const h=setup();h.render({report:{...report,news:[{title:'<img src=x onerror=alert(1)>',source:'测试',url:'javascript:alert(1)',signal:'unknown',analysis:'证据不足',published_at:'2026-11-06T02:00:00Z'}]}});
  const nodes=h.all(h.get('briefing-report-body'));
  assert.ok(nodes.some(n=>n.textContent==='<img src=x onerror=alert(1)>'));
  assert.ok(!nodes.some(n=>n.tag==='img'||n.href?.startsWith('javascript:')));assert.match(h.text(),/证据不足/);
});
test('late morning and absent validation cannot appear as successful forecasts',()=>{
  const h=setup();h.render({report:{...report,kind:'morning',late:true,review:{note:'没有本交易日按时完成的盘前报告',items:[{symbol:'A',signal:'bullish',change_pct:null,matched:null,status:'missing_quote'}]}}});
  assert.match(h.text(),/补生成/);assert.match(h.text(),/未计分/);assert.ok(!h.text().includes('方向一致'));
});
test('failed reports show the failure instead of an empty successful report',()=>{
  const h=setup();h.render({market:'HK',kind:'close',status:'failed',error:'交易日历无覆盖'});
  assert.match(h.text(),/交易日历无覆盖/);assert.ok(h.all(h.get('briefing-report-body')).some(n=>n.className==='briefing-error'));
});
test('domestic financial palette preserves unrelated error and success status semantics',()=>{
  const css=fs.readFileSync('src/quant_news_monitor/ui/styles.css','utf8');
  assert.match(css,/--positive:\s*#b9384c/);assert.match(css,/--negative:\s*#167459/);
  assert.match(css,/\.toast\.error\s*\{[^}]*var\(--danger\)/);
  assert.match(css,/\.status-dot\s*\{[^}]*var\(--success\)/);
});

test('supported opposing news displays disagreement rather than insufficient evidence',()=>{
  const h=setup();h.render({report:{...report,focus:[{name:'甲',symbol:'0001.HK',signal:'mixed',reason:'利多1条、利空1条，消息存在分歧'}]}});
  assert.match(h.text(),/多空分歧/);
  assert.ok(!h.text().includes('证据不足'));
});

function deferred(){let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const oldSnapshot={settings:{enabled:true,auto_export_pdf:true,morning_time:'08:30',close_time:'18:00'},markets:[
  {market:'HK',name:'港股',target_count:1,calendar_status:'ready',timezone:'Asia/Hong_Kong'},
  {market:'US',name:'美股',target_count:1,calendar_status:'ready',timezone:'America/New_York'}],reports:[
  {id:'old',market:'HK',kind:'morning',session_date:'2026-11-06',status:'ready'},
  {id:'old-close',market:'HK',kind:'close',session_date:'2026-11-06',status:'ready'},
  {id:'old-us',market:'US',kind:'morning',session_date:'2026-11-06',status:'ready'}],runtime:{}};
const newSnapshot={...oldSnapshot,reports:[{id:'new',market:'HK',kind:'morning',session_date:'2026-11-09',status:'ready'},...oldSnapshot.reports]};

test('newly requested report remains selected after an overlapping old snapshot finishes',async()=>{
  const poll=deferred();let reads=0;
  const h=setup({api:async(path)=>path==='/api/briefings/run'?{accepted:true,report_id:'new'}:++reads===1?oldSnapshot:reads===2?poll.promise:newSnapshot});
  h.context.window.Briefings.init();await flush();
  assert.equal(h.get('briefing-history').value,'old');
  const refreshing=h.context.window.Briefings.refresh({force:true});
  await h.get('briefing-run').events.click();
  poll.resolve(oldSnapshot);await refreshing;
  await h.context.window.Briefings.refresh({force:true});
  assert.equal(h.get('briefing-history').value,'new');
  assert.match(h.get('briefing-latest-title').textContent,/2026-11-09/);
});

for(const control of ['kind','history'])test(`manual ${control} choice cancels pending automatic report selection`,async()=>{
  const poll=deferred();let reads=0;
  const h=setup({api:async(path)=>path==='/api/briefings/run'?{accepted:true,report_id:'new'}:++reads===1?oldSnapshot:reads===2?poll.promise:newSnapshot});
  h.context.window.Briefings.init();await flush();
  const refreshing=h.context.window.Briefings.refresh({force:true});
  await h.get('briefing-run').events.click();
  if(control==='kind'){
    h.get('briefing-kind').events.change({target:{value:'close'}});h.get('briefing-kind').events.change({target:{value:'morning'}});
  }else h.get('briefing-history').events.change({target:{value:'old'}});
  poll.resolve(oldSnapshot);await refreshing;
  await h.context.window.Briefings.refresh({force:true});
  assert.equal(h.get('briefing-history').value,'old');
});

test('a choice changed before the run response arrives is not overridden afterwards',async()=>{
  const post=deferred();let reads=0;
  const h=setup({api:async(path)=>path==='/api/briefings/run'?post.promise:++reads===1?oldSnapshot:newSnapshot});
  h.context.window.Briefings.init();await flush();
  const generating=h.get('briefing-run').events.click();
  h.get('briefing-kind').events.change({target:{value:'close'}});
  h.get('briefing-kind').events.change({target:{value:'morning'}});
  post.resolve({accepted:true,report_id:'new'});await generating;
  assert.equal(h.get('briefing-history').value,'old');
});

test('selected preview shows actual summary, three relevant highlights, source times and evidence as text',async()=>{
  const h=setup({api:async()=>oldSnapshot,reportApi:async id=>({id,status:'partial',report:{...report,summary:'本期已核验摘要',
    news:[{title:'一般新闻',analysis:'一般影响',source:'甲',published_at:'2026-11-06T02:00:00Z'},
      {title:'<script>不执行</script>',analysis:'关联公告影响',source:'公司公告',published_at:'2026-11-06T01:00:00Z',related:true,url:'javascript:alert(1)'},
      {title:'未列入摘要的新闻',analysis:'完整报告可读',source:'乙'}],
    focus:[{name:'重点标的',signal:'mixed',reason:'供需信息分歧'}],
    sources:[{name:'交易所',status:'partial',as_of:'2026-11-06T02:00:00Z',note:'部分延迟'}],limitations:['部分报价尚未更新']}})});
  h.context.window.Briefings.init();await flush();
  assert.match(h.text('briefing-preview'),/本期已核验摘要/);assert.match(h.text('briefing-preview'),/Asia\/Hong_Kong/);
  assert.match(h.text('briefing-preview'),/公司公告 · 11\/06 09:00/);
  const points=h.all(h.get('briefing-preview')).filter(n=>n.className==='briefing-preview-point');
  assert.equal(points.length,3);assert.match(h.all(points[0]).map(n=>n.textContent).join(' '),/<script>不执行<\/script>/);
  assert.match(h.text('briefing-preview'),/供需信息分歧/);assert.ok(!h.text('briefing-preview').includes('未列入摘要的新闻'));
  assert.ok(!h.all(h.get('briefing-preview')).some(n=>n.tag==='script'||n.href?.startsWith('javascript:')));
  assert.match(h.text('briefing-evidence-body'),/部分报价尚未更新/);assert.match(h.text('briefing-evidence-body'),/部分延迟/);
  assert.ok(!h.get('briefing-evidence').open);
});

test('a slow morning response cannot overwrite the newly selected evening preview',async()=>{
  const morning=deferred();
  const h=setup({api:async()=>oldSnapshot,reportApi:async id=>id==='old'?morning.promise:{id,status:'ready',report:{...report,summary:'晚报当前内容'}}});
  h.context.window.Briefings.init();await flush();
  h.get('briefing-kind').events.change({target:{value:'close'}});await flush();
  assert.match(h.text('briefing-preview'),/晚报当前内容/);
  morning.resolve({id:'old',status:'ready',report:{...report,summary:'过时早报内容'}});await flush();
  assert.match(h.text('briefing-preview'),/晚报当前内容/);assert.ok(!h.text('briefing-preview').includes('过时早报内容'));
  assert.equal(h.get('briefing-history').value,'old-close');
});

test('detail refresh failures preserve cached content and a later unchanged poll retries',async()=>{
  let reads=0,current=oldSnapshot;
  const h=setup({api:async()=>current,reportApi:async id=>{reads++;if(reads===2)throw Error('详情连接中断');return{id,status:'ready',report:{...report,summary:reads>2?'恢复后的内容':'已加载内容'}};}});
  h.context.window.Briefings.init();await flush();
  current={...oldSnapshot,reports:oldSnapshot.reports.map(row=>({...row,completed_at:'2026-11-06T08:30:00Z'}))};
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.match(h.text('briefing-preview'),/详情连接中断/);assert.match(h.text('briefing-preview'),/已加载内容/);
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.match(h.text('briefing-preview'),/恢复后的内容/);assert.ok(!h.text('briefing-preview').includes('详情连接中断'));
});

test('scheduler ticks preserve unchanged preview, open report and reading state without rereading frozen content',async()=>{
  let current=oldSnapshot,reads=0;
  const h=setup({api:async()=>current,reportApi:async id=>{reads++;return{id,status:'ready',report:{...report,market:'GLOBAL',kind:'morning',news:[{title:'完整新闻',source:'测试',signal:'neutral'}]}};}});
  h.context.window.Briefings.init();await flush();await h.get('briefing-open').events.click();
  const preview=h.get('briefing-preview'),body=h.get('briefing-report-body'),evidence=h.get('briefing-evidence-body');
  const previewChild=preview.children[0],bodyChild=body.children[0],evidenceChild=evidence.children[0];
  const disclosure=h.all(body).find(n=>n.tag==='details');disclosure.open=true;
  preview.scrollTop=123;body.scrollTop=246;h.context.document.activeElement=disclosure;
  current={...oldSnapshot,runtime:{last_checked_at:'2026-11-09T02:30:00Z'}};
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.equal(preview.children[0],previewChild);assert.equal(body.children[0],bodyChild);assert.equal(evidence.children[0],evidenceChild);
  assert.equal(disclosure.open,true);assert.equal(preview.scrollTop,123);assert.equal(body.scrollTop,246);
  assert.equal(h.context.document.activeElement,disclosure);assert.equal(reads,1);
});

test('PDF-only state changes update links without replacing preview or an open report',async()=>{
  let pdf={status:'queued'},reads=0;
  const current=()=>({...oldSnapshot,reports:oldSnapshot.reports.map(row=>({...row,pdf}))});
  const h=setup({api:async()=>current(),reportApi:async id=>{reads++;return{id,status:'ready',pdf,report};}});
  h.context.window.Briefings.init();await flush();await h.get('briefing-open').events.click();
  const preview=h.get('briefing-preview').children[0],body=h.get('briefing-report-body').children[0];
  pdf={status:'ready',filename:'ready.pdf'};
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.equal(h.get('briefing-preview').children[0],preview);assert.equal(h.get('briefing-report-body').children[0],body);
  assert.equal(h.get('briefing-pdf-view').hidden,false);assert.equal(h.get('briefing-pdf-download').download,'ready.pdf');assert.equal(reads,1);
});

test('an open report clears a detail error when the same frozen content is successfully read again',async()=>{
  let current=oldSnapshot,reads=0;
  const h=setup({api:async()=>current,reportApi:async id=>{reads++;if(reads===2)throw Error('全文短暂断线');return{id,status:'ready',report};}});
  h.context.window.Briefings.init();await flush();await h.get('briefing-open').events.click();
  current={...oldSnapshot,reports:oldSnapshot.reports.map(row=>({...row,completed_at:'2026-11-06T08:30:00Z'}))};
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.match(h.text(),/全文短暂断线/);assert.match(h.text(),/按已核验数据汇总/);
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.doesNotMatch(h.text(),/全文短暂断线/);assert.match(h.text(),/按已核验数据汇总/);
});

test('PDF export follows queued and ready metadata and provides only current report links',async()=>{
  let pdf={status:'not_exported'};
  const current=()=>({...oldSnapshot,reports:oldSnapshot.reports.map(row=>({...row,pdf}))});
  const h=setup({api:async path=>{if(path==='/api/briefings/export'){pdf={status:'queued'};return{accepted:true,report_id:'old',status:'queued'};}return current();},reportApi:async id=>({id,status:'ready',pdf,report})});
  h.context.window.Briefings.init();await flush();
  assert.equal(h.get('briefing-pdf-export').disabled,false);assert.equal(h.get('briefing-pdf-view').hidden,true);
  await h.get('briefing-pdf-export').events.click();await flush();
  assert.equal(h.get('briefing-pdf-export').disabled,true);assert.equal(h.get('briefing-pdf-view').href,undefined);
  assert.equal(h.calls.find(row=>row.path==='/api/briefings/export').options.body.id,'old');
  pdf={status:'ready',filename:'港股早报.pdf',exported_at:'2026-11-06T08:30:00Z'};
  await h.context.window.Briefings.refresh({force:true});await flush();
  assert.equal(h.get('briefing-pdf-export').hidden,true);assert.equal(h.get('briefing-pdf-view').hidden,false);
  assert.equal(h.get('briefing-pdf-view').href,'/api/briefings/pdf?id=old');assert.equal(h.get('briefing-pdf-view').target,'_blank');
  assert.match(h.get('briefing-pdf-view').rel,/noopener/);assert.equal(h.get('briefing-pdf-download').href,'/api/briefings/pdf?id=old&download=1');
  assert.equal(h.get('briefing-pdf-download').download,'港股早报.pdf');
});

test('a late PDF export response remains attached to its original report',async()=>{
  const exporting=deferred();let exported=false;
  const h=setup({api:async path=>path==='/api/briefings/export'?exporting.promise:oldSnapshot,
    reportApi:async id=>({id,status:'ready',report:{...report,summary:id},pdf:{status:id==='old'&&exported?'ready':'not_exported',filename:'old.pdf'}})});
  h.context.window.Briefings.init();await flush();
  const saving=h.get('briefing-pdf-export').events.click();
  h.get('briefing-kind').events.change({target:{value:'close'}});await flush();
  exported=true;exporting.resolve({accepted:true,report_id:'old',status:'ready'});await saving;await flush();
  assert.equal(h.get('briefing-history').value,'old-close');assert.match(h.text('briefing-preview'),/old-close/);
  assert.equal(h.get('briefing-pdf-view').hidden,true);assert.equal(h.get('briefing-pdf-view').href,undefined);
  assert.equal(h.get('briefing-pdf-export').disabled,false);
});

test('failed PDF export exposes a readable reason and retry remains enabled',async()=>{
  const h=setup({api:async path=>{if(path==='/api/briefings/export')throw Error('目标目录没有写入权限，请更换保存位置');return oldSnapshot;}});
  h.context.window.Briefings.init();await flush();await h.get('briefing-pdf-export').events.click();
  assert.equal(h.get('briefing-pdf-export').textContent,'重试PDF');assert.equal(h.get('briefing-pdf-export').disabled,false);
  assert.equal(h.get('briefing-pdf-view').hidden,true);assert.match(h.text('briefing-evidence-body'),/目标目录没有写入权限/);
  const why=h.all(h.get('briefing-pdf-status')).find(n=>n.tag==='button');assert.ok(why);why.events.click();
  assert.equal(h.get('briefing-evidence').open,true);
});

test('automatic PDF setting retains unsaved edits through polling and saves the selected value',async()=>{
  let current=oldSnapshot,posted;
  const h=setup({api:async(path,options)=>{if(path==='/api/briefings/settings'){posted=options.body;current={...current,settings:posted};return{settings:posted};}return current;}});
  h.context.window.Briefings.init();await flush();
  const form=h.get('briefing-settings-form');assert.equal(form.elements.auto_export_pdf.checked,true);
  form.elements.auto_export_pdf.checked=false;form.events.input();
  current={...oldSnapshot,runtime:{checked_at:'changed'}};await h.context.window.Briefings.refresh({force:true});await flush();
  assert.equal(form.elements.auto_export_pdf.checked,false);
  await form.events.submit({preventDefault(){}});
  assert.equal(posted.auto_export_pdf,false);assert.equal(posted.enabled,true);assert.equal(form.elements.auto_export_pdf.checked,false);
  assert.equal(posted.morning_time,'08:30');assert.equal(posted.close_time,'18:00');
});

test('comprehensive report replaces market selector and requests a fresh revision',async()=>{
  const h=setup({api:async path=>path==='/api/briefings/run'?{accepted:true,report_id:'global'}:oldSnapshot});
  h.context.window.Briefings.init();await flush();await h.get('briefing-run').events.click();
  const body=h.calls.find(row=>row.path==='/api/briefings/run').options.body;
  assert.equal(body.market,'GLOBAL');assert.equal(body.kind,'morning');assert.equal(body.refresh,true);
  const html=fs.readFileSync('src/quant_news_monitor/ui/index.html','utf8');
  assert.ok(!html.includes('id="briefing-market"'));assert.ok(html.includes('综合早报'));
});

test('four-market explanations and their actual quote sessions appear in the same report',()=>{
  const h=setup();h.render({report:{...report,market:'GLOBAL',markets:['CN','US','HK','KR'].map(m=>({market:m,name:m,phase:'盘前',quote_session_date:'2026-11-06'})),narrative:{...narrative,market_views:['CN','US','HK','KR'].map(m=>({market:m,summary:m+'主线',drivers:m+'驱动',watch:m+'验证',update:m+'上期对照',refs:['N1']}))}}});
  const content=h.text();for(const m of ['CN','US','HK','KR'])for(const suffix of ['主线','驱动','验证','上期对照'])assert.ok(content.includes(m+suffix));
  assert.match(content,/四地市场/);assert.match(content,/2026-11-06/);
});

test('full report places index analysis by the data and shows narrative, review and market-detail tables',()=>{
  const h=setup();
  h.render({report:{...report, market:'GLOBAL', front_page:{markets:[{label:'纳斯达克',change_pct:1.2}],
    market_analysis:[{text:'科技强于宽基',refs:['Q1']}]}, sections:[{title:'产业与行业动态',rows:[{title:'设备订单',detail:'交付值得跟踪',refs:['N1']}]}],
    us_update:[{title:'美股分时行情',rows:[{title:'QQQ · 盘前',detail:'151.00 USD'}]},{title:'美股已发布财报',rows:[{title:'业绩披露样本',url:'https://example.test/results'}]}],
    narrative:{...narrative,hypotheses:[{event:'订单扩张',sector:'芯片板块',signal:'bullish',impact:'需求抬升',validation:'观察订单兑现',refs:['N1']}]},
    narrative_review:{note:'依冻结观点回看',items:[{origin_date:'2026-11-09',origin_kind:'morning',event:'昨日需求假说',sector:'半导体',
      intraday:{status:'aligned',change_pct:2,source:'盘中样本',source_url:'https://example.test/quote'},
      next_day:{status:'opposed',change_pct:-1,reason:'收盘走势反转',relative_change_pct:-1.5,benchmark_change_pct:.5,
        benchmark_name:'韩国宽基',benchmark_source:'指数样本',benchmark_source_url:'https://example.test/benchmark'},
      week:{status:'pending',reason:'一周观察未到期'},
      followup:[{title:'订单进展报道',source:'公司资料',url:'https://example.test/updates'}],
      pricing:{status:'pending',reason:'等待定价依据'}}]},
    market_detail:{activity:[{market:'CN',name:'沪深市场',turnover:900000000,currency:'CNY',note:'资金流来源暂缺'}],
      analysis:[{text:'量能需要后续交易日验证',refs:['Q1']}],
      sectors:[{market:'CN',name:'半导体板块',change_pct:2.3,rank:1}],
      leaders:[{market:'CN',name:'龙头样本',symbol:'600000.SS',change_pct:4,sector:'半导体'}]}}});
  const content=h.text();
  assert.ok(content.indexOf('纳斯达克') < content.indexOf('科技强于宽基'));
  assert.ok(content.indexOf('科技强于宽基') < content.indexOf('持仓组合涨跌'));
  for(const value of ['产业与行业动态','设备订单','交付值得跟踪','订单扩张','芯片板块','利好','需求抬升','昨日需求假说',
    '收盘走势反转','韩国宽基','-1.50 个百分点','一周观察未到期','订单进展报道','等待定价依据','资金流来源暂缺','量能需要后续交易日验证','半导体板块','龙头样本'])assert.ok(content.includes(value),value);
  assert.ok(h.all(h.get('briefing-report-body')).some(n=>n.href==='https://example.test/quote'));
  assert.ok(h.all(h.get('briefing-report-body')).some(n=>n.href==='https://example.test/updates'));
  assert.ok(h.all(h.get('briefing-report-body')).some(n=>n.href==='https://example.test/benchmark'));
  assert.match(content,/QQQ · 盘前/);assert.match(content,/151.00 USD/);
  assert.ok(h.all(h.get('briefing-report-body')).some(n=>n.href==='https://example.test/results'));
});

test('automatic comprehensive updates become visible while an explicit history choice stays pinned',async()=>{
  const first={id:'g1',market:'GLOBAL',kind:'morning',session_date:'2026-11-09',created_at:'2026-11-09T00:30:00Z',revision:1,status:'ready'};
  const second={...first,id:'g2',created_at:'2026-11-09T02:30:00Z',revision:2};
  let current={...oldSnapshot,reports:[first]};
  const h=setup({api:async()=>current});h.context.window.Briefings.init();await flush();
  current={...current,reports:[second,first]};await h.context.window.Briefings.refresh({force:true});await flush();
  assert.equal(h.get('briefing-history').value,'g2');assert.match(h.get('briefing-latest-title').textContent,/第2版/);
  h.get('briefing-history').events.change({target:{value:'g1'}});
  current={...current,reports:[{...second,id:'g3',revision:3,created_at:'2026-11-09T03:30:00Z'},second,first]};
  await h.context.window.Briefings.refresh({force:true});await flush();assert.equal(h.get('briefing-history').value,'g1');
});
