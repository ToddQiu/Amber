const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
const at=()=>new Date().toISOString();
const make=(title,summary='',url='https://finance.sina.com.cn/synthetic-news.shtml')=>({title,summary,url,
  source:'[合成] 公开摘录',published_at:at(),collected_at:at(),topics:[]});
const event=(key,value)=>({currentTarget:{dataset:{key}},detail:{value}});
function analyze(title,summary=''){
  const engine=require('../miniprogram/services/news'),directory=require('../miniprogram/services/presentation').catalog({includeCustom:false});
  return engine.analyze(make(title,summary),directory);
}

test('headline and excerpt link to independent company evidence, not a universal score',()=>{
  fixture();const item=analyze('苹果营收增长，而微软营收下滑');
  assert.equal(item.stance,'unknown');
  assert.equal(item.assessments.find(row=>row.target==='US:AAPL').stance,'bullish');
  assert.equal(item.assessments.find(row=>row.target==='US:MSFT').stance,'bearish');
  const opinions=analyze('苹果利好而微软利空');
  assert.equal(opinions.assessments.find(row=>row.target==='US:AAPL').stance,'bullish');
  assert.equal(opinions.assessments.find(row=>row.target==='US:MSFT').stance,'bearish');
  assert.ok(opinions.assessments.every(row=>row.risk_flags.some(flag=>flag.includes('观点'))));
  assert.doesNotMatch(JSON.stringify(item),/"probability"|"up_probability"/);
});
test('denials, negation, future conditions, historical statements and unattributed quotes are not bullish facts',()=>{
  fixture();for(const title of ['微软否认上调业绩指引','微软未上调业绩指引','微软去年上调业绩指引',
    '微软如果营收增长将上调业绩指引','微软计划上调业绩指引','微软传闻上调业绩指引','微软“上调业绩指引”']){
    const row=analyze(title).assessments.find(row=>row.target==='US:MSFT');
    assert.equal(row.stance,'unknown',title);assert.equal(row.direction,null,title);
    assert.ok(row.clauses.some(clause=>clause.status!=='asserted'),title);
  }
  const corrected=analyze('微软上调业绩指引','微软否认上调业绩指引，相关报道不实。').assessments[0];
  assert.equal(corrected.stance,'unknown');assert.ok(corrected.clauses.some(row=>row.status==='contradicted_by_summary'));
});
test('true contrast does not leak negation; single-subject mixed signals are mixed, not missing',()=>{
  fixture();const item=analyze('微软否认上调业绩指引，但是微软营收增长');
  assert.equal(item.assessments[0].stance,'bullish');
  const mixed=analyze('微软营收增长，但是利润下滑').assessments[0];
  assert.equal(mixed.stance,'neutral');assert.equal(mixed.evidence_status,'mixed');
  assert.ok(mixed.risk_flags.includes('同一主体多空线索并存'));
});
test('an industry headline is not assigned to a company mentioned only later in its excerpt',()=>{
  fixture();const row=analyze('全行业利润下滑','苹果发布最新产品。').assessments[0];
  assert.equal(row.target,'US:AAPL');assert.equal(row.stance,'unknown');assert.equal(row.direction,null);
  assert.ok(row.clauses.some(clause=>clause.field==='title'&&clause.status==='missing'));
  const company=analyze('苹果发布最新业绩','营收增长。').assessments[0];assert.equal(company.stance,'bullish');
});
test('no numeric expectation baseline means surprise-only claims stay unverified; price-only is not a prediction',()=>{
  fixture();const missing=analyze('苹果营收大幅超预期').assessments[0];
  assert.equal(missing.expected_baseline_available,false);assert.equal(missing.stance,'unknown');
  const baseline=analyze('苹果营收超预期，营收 120 亿元，市场预期 100 亿元').assessments[0];
  assert.equal(baseline.expected_baseline_available,true);assert.equal(baseline.stance,'bullish');
  const price=analyze('微软股价上涨').assessments[0];assert.equal(price.stance,'unknown');assert.equal(price.direction,null);
  assert.ok(price.risk_flags.some(flag=>flag.includes('已发生')));
});
test('entity names, cashtags and word boundaries avoid search-category and ambiguous ticker mistakes',()=>{
  fixture();assert.equal(analyze('网络安全与企业内容管理行业动态').assessments.length,0);
  assert.equal(analyze('it is NOW approved').assessments.length,0);
  assert.ok(analyze('$NOW approved').assessments.some(row=>row.target==='US:NOW'));
  assert.equal(analyze('汽车部件升级','文 | 《BUG》栏目：汽车不是召回').assessments.length,0);
  assert.ok(analyze('BUG ETF 股价上涨').assessments.some(row=>row.target==='US:BUG'));
  assert.equal(analyze('微软没有发生召回').assessments[0].stance,'unknown');
  assert.equal(analyze('微软不是召回').assessments[0].stance,'unknown');
  const korea=analyze('三星电子营收增长，海力士营收下滑');
  assert.equal(korea.assessments.find(row=>row.target==='KR:005930.KS').stance,'bullish');
  assert.equal(korea.assessments.find(row=>row.target==='KR:000660.KS').stance,'bearish');
});
test('Sina intros are parsed as excerpts, never renamed as full article text',()=>{
  fixture();const direct=require('../miniprogram/services/direct'),item=direct.parseNews({result:{status:{code:0},data:[{
    title:'微软发布最新消息',intro:'微软公布营收增长。',url:'https://finance.sina.com.cn/test.shtml',ctime:String(Math.floor(Date.now()/1000))}]}},at())[0];
  assert.equal(item.stance,'bullish');assert.equal(item.analysis_scope,'标题与公开摘录');assert.match(item.summary,/营收增长/);
  assert.ok(item.assessments[0].clauses.some(row=>row.field==='summary'&&row.status==='asserted'));
});
test('news archive deduplicates refreshes and syndicated titles, removes private/unsafe/old data and retains provider time',()=>{
  const {storage}=fixture(),news=require('../miniprogram/services/news'),first=make('微软营收增长');
  const syndicated={...first,url:'https://finance.sina.com.cn/republished.shtml',title:' 微软 营收增长！'};
  const privateRow={...make('私有持仓'),private:true};
  news.remember([first,first,syndicated,privateRow,{...first,title:'旧闻',published_at:'2020-01-01T00:00:00Z'},
    {...first,title:'坏来源',url:'https://finance.sina.com.cn@evil.invalid/a'}]);
  assert.equal(news.readArchive().length,1);assert.equal(news.readArchive()[0].published_at,first.published_at);
  assert.doesNotMatch(JSON.stringify(storage.get(news.KEY)),/私有持仓|evil.invalid/);
  news.remember(news.merge([first,...news.readArchive()]));assert.equal(news.readArchive().length,1);
});
test('24h summaries and sentiment use per-target dedup samples, never invent missing news or popularity',()=>{
  fixture();const engine=require('../miniprogram/services/news'),item=analyze('苹果营收增长而微软营收下滑');
  const old={...item,url:item.url+'?old',published_at:new Date(Date.now()-25*3600000).toISOString()};
  const groups=engine.sentiment([item,old]);assert.equal(groups.find(row=>row.id==='US:AAPL').bullish,1);
  assert.equal(groups.find(row=>row.id==='US:MSFT').bearish,1);
  const missing=engine.summary([item],'US:UNKNOWN');assert.equal(missing.total,0);assert.match(missing.text,/不表示/);
  assert.equal(engine.summary([item],'US:MSFT').counts.bearish,1);assert.match(engine.summary([item]).coverage,/非过去 24 小时全网/);
});
test('personal catalog names/quantities and social posts never enter public news cache or source requests',async()=>{
  const {requests,storage}=fixture(),w=require('../miniprogram/services/workspace'),api=require('../miniprogram/services/api');
  w.saveWatch({key:'US:PRIVATE',name:'私人名字',brief:'私有研究正文'});
  const pending=api.snapshot('overview');requests.shift().success({statusCode:200,data:{result:{status:{code:0},data:[{
    title:'私人名字营收增长',intro:'无公开主体依据',url:'https://finance.sina.com.cn/no-private.shtml',ctime:String(Math.floor(Date.now()/1000))}]}}});
  const result=await pending;assert.equal(result.data.news[0].assessments.length,0);
  assert.doesNotMatch(JSON.stringify(storage.get('signal.news.archive.v1')),/私有研究正文/);
  assert.equal(requests.length,0);
});
test('news refresh immediately updates existing asset research from its original quote timestamp',async()=>{
  const {requests,storage}=fixture(),api=require('../miniprogram/services/api'),quoteTime=new Date(Date.now()-60000).toISOString();
  storage.set('signal.public.market',{origin:'direct-v1',snapshot:{schema_version:1,audience:'public',read_only:true,view:'market',
    data_as_of:quoteTime,served_at:quoteTime,data:{assets:[{key:'GOLD',price:1000,price_time:quoteTime,unit:'USD / 盎司',source:'[合成]'}],news:[]}}});
  const pending=api.snapshot('overview');requests.shift().success({statusCode:200,data:{result:{status:{code:0},data:[{
    title:'黄金需求强劲',url:'https://finance.sina.com.cn/gold-fixture.shtml',ctime:String(Math.floor(Date.now()/1000))}]}}});
  await pending;const card=api.cached('research').data.items[0];assert.equal(card.data_as_of,quoteTime);assert.equal(card.evidence.length,1);
  assert.match(card.facts,/1 条/);assert.equal(card.stance,'unknown');
});
test('background invalidation cannot write news archive, and failed source checks back off with accurate status',async()=>{
  const {requests,storage}=fixture(),api=require('../miniprogram/services/api');
  const pending=api.snapshot('overview'),rejected=assert.rejects(pending,/页面已暂停/);api.suspend();
  requests.shift().success({statusCode:200,data:{result:{status:{code:0},data:[]}}});await rejected;
  assert.equal(storage.has('signal.news.archive.v1'),false);
  const denied=api.readSource('https://query1.finance.yahoo.com/test',60000),deniedAssertion=assert.rejects(denied,/request 域名/);
  requests.shift().fail({errMsg:'request:fail url not in domain list'});await deniedAssertion;
  await assert.rejects(api.readSource('https://query1.finance.yahoo.com/test',60000),/request 域名/);assert.equal(requests.length,0);
  const states=api.sourceStatus();assert.match(states.find(row=>row.label==='股票 / 韩股图表').status,/request 域名/);
  assert.equal(states.find(row=>row.host==='https://api.gold-api.com').label,'黄金现货');
});
test('sentiment sorting/preferences and each news analysis open real secondary pages; public shares contain no cached IDs',()=>{
  const {calls}=fixture(),engine=require('../miniprogram/services/news');engine.remember([analyze('苹果营收增长而微软营收下滑')]);
  const page=loadPage('monitor',{tab:'sentiment'});page.visible=true;page.render();page.sortChange(event('', '2'));
  assert.equal(page.data.rows[0].id,'US:MSFT');page.open({currentTarget:{dataset:{index:0}}});assert.match(calls.at(-1)[1].url,/kind=sentiment/);
  const again=loadPage('monitor',{tab:'sentiment'});assert.equal(again.data.sortIndex,2);
  const details=loadPage('detail',{kind:'sentiment',id:'US:MSFT'});details.onShow();assert.equal(details.data.error,'');assert.equal(details.data.relatedNews.length,1);
  const id=details.data.relatedNews[0].id,news=loadPage('detail',{kind:'news',id});news.onShow();assert.equal(news.data.newsAnalyses.length,2);
  news.newsAnalysis({currentTarget:{dataset:{id:news.data.newsAnalyses[0].id}}});assert.match(calls.at(-1)[1].url,/kind=news_analysis/);
  const assessment=loadPage('detail',{kind:'news_analysis',id:news.data.newsAnalyses[0].id});assessment.onShow();assert.equal(assessment.data.error,'');
  assert.ok(assessment.data.sections.some(row=>row.label==='语句归属与排除'));assert.equal(assessment.onShareAppMessage().path,'/pages/overview/index');
  assessment.createResearch();const editorURL=calls.at(-1)[1].url,seed=new URL('https://qa.invalid'+editorURL).searchParams.get('seed');
  const draft=wx.getStorageSync('signal.draft.'+seed);assert.equal(draft.evidence[0].role,'lead');assert.ok(draft.facts);assert.ok(draft.evidence[0].as_of);
});
test('date-snapshot refresh explicitly responds without unrelated quote requests and private data remains intact',async()=>{
  const {requests,calls}=fixture(),page=loadPage('research');page.visible=true;page.setData({tab:'landscape'});
  await page.refresh();assert.equal(requests.length,0);assert.ok(calls.some(row=>row[0]==='toast'&&row[1].title.includes('日期快照')));
  assert.equal(page.data.loading,false);assert.equal(page.data.error,'');
});
