const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const DAY=86400000,now=Date.parse('2026-10-23T12:00:00Z'),iso=t=>new Date(t).toISOString();
const history=(growth=1,at=now)=>({source:'QA synthetic',points:Array.from({length:35},(_,i)=>({time:iso(at-(35-i)*DAY),close:100+growth*i,adjusted_close:100+growth*i,volume:i<28?100:200}))});
const event=(changes={})=>({target:'US:AAPL',title:'Company earnings',kind:'earnings',date:'2026-10-30',status:'estimated',source_url:'https://example.com/earnings',observed_at:iso(now-DAY),...changes});
const post=(changes={})=>({title:'Company earnings on 2026-10-30',targets:['US:AAPL'],url:'https://example.com/story',published_at:iso(now-5*DAY),observed_at:iso(now-4*DAY),source:'QA',...changes});
const study=(events=[event()],posts=[],h=history(),b=history(0))=>C.eventStudy(h,events,'US:AAPL',now,b,posts);
test('event linkage joins actual returns, benchmark and dated evidence without asserting causation',()=>{
 const s=study([event()],[post()]);assert.equal(s.links[0].status,'事件前相对走强');assert.equal(s.links[0].evidenceCount,1);assert.equal(s.path.length,8);assert.equal(s.past.volumeRatio,2);
 assert.equal(s.path[0].cumulative,0);assert.equal(s.path[7].cumulative,s.past.return7);assert.equal(s.path[7].benchmark,0);
 assert.match(s.links[0].interpretation,/不代表事件导致/);assert.match(s.links[0].expected,/尚无已核验/);assert.match(s.method,/非显著性/);
 assert.equal(s.links[0].evidence[0].timing,'价格窗口内公开');
});
test('relative weakness, market-wide movement and incomparable history are separated',()=>{
 assert.equal(study([event()],[],history(-1)).links[0].status,'事件前相对走弱');
 assert.equal(study([event()],[],history(),history()).links[0].status,'相对变化不明显');
 const b=history();delete b.points[0].adjusted_close;
 assert.equal(study([event()],[],history(),b).links[0].status,'仅价格观察');
 assert.equal(study([event()],[],history(),b).excess7,null);
});
test('inclusive D14 boundary is independent of clock time; D15 and future receipt excluded',()=>{
 const events=[event({title:'D14',date:'2026-11-06'}),event({title:'D15',date:'2026-11-07'}),event({title:'unknown yet',observed_at:iso(now+DAY)})];
 for(const time of ['2026-10-23T00:00:00Z','2026-10-23T23:59:59Z'])assert.deepEqual(C.eventStudy(history(),events,'US:AAPL',Date.parse(time)).events.map(e=>e.title),['D14']);
});
test('same-title sources retain date disagreement and same IDs never cross companies',()=>{
 const s=study([event({event_id:'report'}),event({source_url:'https://other.example/report',date:'2026-10-31'}),event({event_id:'report',target:'US:MSFT',status:'cancelled'})]);
 assert.equal(s.links.length,2);assert.ok(s.links.every(r=>!r.canDraft&&r.status==='日期待核对'));
});
test('matching earnings sources share one analysis while contradictory status blocks freezing',()=>{
 const events=[event(),event({source_url:'https://other.example/earnings',observed_at:iso(now)})];
 const s=study(events);assert.equal(s.links.length,1);assert.equal(s.links[0].sources.length,2);
 assert.equal(study([events[0],{...events[1],status:'cancelled'}]).links.find(r=>r.event.status!=='cancelled').canDraft,false);
 assert.equal(C.validateImport({events:[{...event(),first_observed_at:'2000-01-01'}]},now).events[0].first_observed_at,iso(now));
});
test('latest cancellation or reschedule supersedes its own source, not the other sources',()=>{
 const initial=event({event_id:'event'}),cancel=event({event_id:'event',status:'cancelled',observed_at:iso(now)});
 assert.equal(study([initial,cancel]).links[0].status,'已取消');
 const moved={...cancel,status:'estimated',date:'2026-11-20'};assert.equal(study([initial,moved]).links.length,0);
 assert.match(C.eventFollowup({inputs:{events:[initial]}},[moved],now)[0].status,/变更/);
 assert.match(C.eventFollowup({inputs:{events:[initial]}},[],now)[0].status,/不能视为已取消/);
});
test('multi-company mentions and generic news never become precise event proof',()=>{
 const s=study([event()],[post({targets:['US:AAPL','US:MSFT']}),post({title:'Sales and strategy',url:'https://example.com/other'}),post({observed_at:iso(now+DAY)}),post({published_at:iso(now+DAY)})]);
 assert.equal(s.links[0].evidenceCount,0);assert.match(s.links[0].gaps.join(),/不等于事件证据/);
});
test('publication and collection clocks remain distinct; late ingestion cannot backfill a signal',()=>{
 const s=study([event()],[post({observed_at:iso(now)})]);
 assert.match(s.links[0].evidence[0].receipt,/不能倒填/);
 assert.match(s.links[0].receipt,/首次观察/);
 const remembered=C.rememberEvents([event({observed_at:iso(now)})],[event({first_observed_at:iso(now-5*DAY)})]);
 assert.equal(remembered[0].first_observed_at,iso(now-5*DAY));
 assert.equal(C.rememberEvents([event({date:'2026-11-01'})],remembered)[0].first_observed_at,iso(now-DAY));
});
test('missing, stale, future-source, conflicting and long-gap data cannot enable event drafts',()=>{
 for(const e of [event({status:'cancelled'}),event({date_conflict:true}),event({data_as_of:iso(now-15*DAY)}),event({data_as_of:iso(now+1)}),event({source_url:''})])assert.equal(study([e]).links[0].canDraft,false);
 for(const h of [{points:[]},history(1,now-8*DAY),{points:history().points.slice(0,5).concat(history().points.slice(-3))}])assert.equal(study([event()],[],h).links[0].canDraft,false);
});
test('news leads require single-company attribution, explicit valid dates and no cancellation language',()=>{
 assert.equal(C.newsEventLeads([post()], 'US:AAPL',now).length,1);
 for(const p of [post({targets:['US:AAPL','US:MSFT']}),post({title:'Earnings postponed until 2026-10-30'}),post({title:'会议 10月30日'}),post({title:'财报 2026-02-30'}),post({title:'Earnings 2026-11-07'}),post({title:'财报另行通知。2026-10-30为其他事项'}),post({published_at:iso(now-31*DAY)}),post({observed_at:''})])assert.equal(C.newsEventLeads([p],'US:AAPL',now).length,0,p.title);
});
test('event draft is explicit, preserves manual work and freezes only its selected event',()=>{
 const s=study([event(),event({title:'Product event',kind:'launch',source_url:'https://example.com/product'})],[post()]);
 const draft=C.eventDraft(s,s.links[0].key,{note:'Manual research',direction:-1});assert.match(draft.note,/^Manual research/);assert.equal(draft.direction,'-1');
 assert.deepEqual(C.eventDraft(s,s.links[0].key,draft),draft);
 assert.throws(()=>C.eventDraft(s,s.links[1].key,draft),/另一事件/);
 assert.throws(()=>C.eventDraft(s,s.links[0].key,{note:'x'.repeat(4000)}),/原草稿未修改/);
 const frozen=C.freeze('US:AAPL',history(),s.events,{...draft,posts:[post()]},now);assert.equal(frozen.inputs.events.length,1);assert.equal(frozen.inputs.posts.length,1);
 assert.throws(()=>C.freeze('US:AAPL',history(),[event({date:'2026-10-31'})],draft,now),/日期已变更/);
 assert.throws(()=>C.freeze('US:AAPL',history(),[event({status:'cancelled'})],draft,now),/已失效/);
});
test('mini uses shared linkage, preserves manual drafts on refresh and archives selected evidence',()=>{
 const env=fixture();wx.pageScrollTo=()=>{};const at=Date.now(),books=require('../legacy/miniprogram/services/portfolio_books');
 const e=event({date:iso(at+7*DAY).slice(0,10),observed_at:iso(at-DAY)});
 env.storage.set(books.key('signal.portfolio-research.v1'),{histories:{'US:AAPL':history(1,at),'US:SPY':history(0,at)},events:[e],peers:[],posts:[],errors:[]});
 const page=loadPage('portfolio-research');page.render();assert.equal(page.data.eventLinks.length,1);
 page.setData({note:'User analysis',author:'QA analyst'});page.eventDraft({currentTarget:{dataset:{key:C.eventKey(e)}}});
 assert.equal(page.data.tab,3);assert.match(page.data.note,/^User analysis/);assert.equal(page.data.event_key,C.eventKey(e));
 const note=page.data.note;page.render();assert.equal(page.data.note,note);page.saveDraft();
 const reopened=loadPage('portfolio-research');assert.equal(reopened.data.event_key,C.eventKey(e));reopened.render();reopened.freeze();
 const saved=require('../legacy/miniprogram/services/portfolio_research').read().records;assert.equal(saved.length,1);assert.equal(saved[0].inputs.events.length,1);assert.equal(saved[0].event_key,C.eventKey(e));
 reopened.newJudgment();assert.equal(reopened.data.event_key,'');
});
