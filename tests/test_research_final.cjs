const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const {fixture,loadPage}=require('./mini_harness.cjs');
const DAY=86400000,now=Date.now();
const points=(count=140)=>Array.from({length:count},(_,i)=>({time:new Date(now-(count-i)*DAY).toISOString(),close:100+i+Math.sin(i),adjusted_close:50+i/2+Math.sin(i)/2,volume:1000+i}));
const event=()=>({target:'US:AAPL',title:'Research fixture',date:new Date(now+7*DAY).toISOString().slice(0,10),status:'estimated',source_url:'https://www.apple.com/newsroom/',observed_at:new Date(now).toISOString()});
const judgment={method:'event-forward-v2',author:'Team analyst',note:'Test evidence',expectation:'Consensus source not yet validated',confirmation:'Event proceeds and guidance improves',invalidation:'Event cancelled or guidance lowered',benchmark:'US:SPY',direction:1,fee_bps:5,slippage_bps:5,tax_bps:2,borrow_bps:100};

test('risk denominator, top-five rule and unknown-sector coverage are explicit',()=>{
 const rows=[{market:'US',symbol:'A',name:'A',value:80,sector:'Technology'},{market:'US',symbol:'B',value:20}],account={cash_base:100,top5_limit:40};
 const total=C.portfolio(rows,account),invested=C.portfolio(rows,account,{},[],{basis:'invested'});
 assert.equal(total.top5,50);assert.equal(invested.top5,100);assert.equal(invested.cash,50);assert.equal(total.coverage.sector,80);assert.equal(total.coverage.unknownValue,20);assert.match(total.alerts.join(' '),/前五大/);
 assert.equal(C.portfolio(rows,{cash_base:null}).max,null);
});

test('strict correlation requires adjusted series and honors 60/120 windows',()=>{
 const history={points:points()},raw={points:history.points.map(({adjusted_close,...p})=>p)};
 assert.equal(C.correlations({a:history,b:history},now,{strictAdjusted:true,window:60})[0].samples,60);
 assert.equal(C.correlations({a:history,b:history},now,{strictAdjusted:true,window:120})[0].samples,120);
 assert.equal(C.correlations({a:history,b:raw},now,{strictAdjusted:true})[0].correlation,null);
 assert.ok(C.correlations({a:history,b:history},now,{strictAdjusted:true})[0].correlation>.999);
 assert.equal(history.points[0].close,100);
});

test('ETF pair overlap rejects partial, negative, unresolved and derivative weights',()=>{
 const positions=['A','B'].map(symbol=>({market:'US',symbol,value:100}));
 const fund={as_of:'2026-11-30',holdings:[{key:'US:AAPL',type:'stock',weight:60},{key:'CASH:USD',type:'cash',weight:40}]};
 const valid=C.lookthrough(positions,{A:fund,B:fund},{basis:'total',cash_base:200});
 assert.equal(valid.pairs[0].overlap,60);assert.equal(valid.rows.find(r=>r.target==='US:AAPL').weight,30);
 for(const holding of [{key:'US:AAPL',weight:10},{key:'FUT:A',type:'future',weight:100},{key:'US:AAPL',weight:-10},{name:'unresolved',weight:100}])assert.equal(C.lookthrough(positions,{A:fund,B:{as_of:'2026-11-30',holdings:[holding]}}).pairs[0].overlap,null);
 assert.equal(C.lookthrough(positions,{A:fund,B:{...fund,as_of:'2026-11-29'}}).pairs[0].overlap,null);
 assert.match(C.lookthrough([{market:'US',symbol:'E',value:1,asset_type:'ETF'}]).unknown[0],/底层数据缺失/);
});

test('industry metrics require matching financial periods and latest peer evidence wins',()=>{
 const metric={value:1,basis:'PB reported',currency:'ratio',as_of:new Date(now).toISOString(),period:'2026Q2'};
 const own={target:'US:A',market:'US',industry:'Major Banks',pb:metric,observed_at:new Date(now-1000).toISOString()};
 assert.deepEqual(C.peerProfile(own.industry).metrics,['pb','roe','npl','pe','dividend_yield','volatility','market_cap']);
 assert.ok(C.peerProfile('Application Software').metrics.includes('retention'));
 assert.equal(C.peers('US:A',[own,{...own,target:'US:B',pb:{...metric,value:2}}])[0].comparison[0].delta,1);
 assert.equal(C.peers('US:A',[own,{...own,target:'US:B',pb:{...metric,period:'2026Q1'}}])[0].comparison[0].delta,null);
 assert.equal(C.peerRows([own,{...own,observed_at:new Date(now).toISOString(),name:'new'}])[0].name,'new');
});

test('7-day benchmark differences require identical dates and adjustment basis',()=>{
 const h={points:points()},raw={points:h.points.map(({adjusted_close,...p})=>p)};
 assert.equal(C.eventStudy(h,[event()],'US:AAPL',now,h).excess7,0);
 assert.equal(C.eventStudy(h,[event()],'US:AAPL',now,raw).excess7,null);
 assert.equal(C.eventStudy(h,[event()],'US:AAPL',now,{points:h.points.slice(0,-1)}).excess7,null);
});

test('v2 freeze requires attributable conditions, valid sources and costs',()=>{
 for(const key of ['author','expectation','confirmation','invalidation','benchmark'])assert.throws(()=>C.freeze('US:AAPL',{points:points()},[event()],{...judgment,[key]:''},now));
 assert.throws(()=>C.freeze('US:AAPL',{points:points()},[{...event(),source_url:''}],judgment,now));
 assert.throws(()=>C.freeze('US:AAPL',{points:points()},[event()],{...judgment,tax_bps:-1},now));
 assert.equal(C.freeze('US:AAPL',{points:points()},[event()],judgment,now).author,'Team analyst');
});

test('fee, tax, borrow, benchmark and neutral observation are separate in review',()=>{
 const history={points:points(60)},created=Date.parse(history.points[10].time)+1,due=created+14*DAY;
 const record={...judgment,target:'US:AAPL',created_at:new Date(created).toISOString(),due_at:new Date(due).toISOString(),direction:-1};
 const result=C.backtest([record,{...record,direction:0}],{'US:AAPL':history,'US:SPY':history},now);
 const row=result.rows[0];assert.equal(row.status,'evaluated');assert.equal(row.excess,0);assert.ok(row.costs>.22);assert.ok(row.net<row.gross);assert.ok(row.adverse<0);assert.equal(result.rows[1].net,null);
});

test('propagation quality rejects changing coverage and same-platform comparisons',()=>{
 const rows=Array.from({length:160},(_,i)=>['news','social'].map(platform=>({target:'US:AAPL',platform,date:new Date(now-(160-i)*DAY).toISOString().slice(0,10),count:30+Math.round(10*Math.sin(i/3)),total:100,source:platform,coverage:'fixed',observed_at:new Date(now-(160-i)*DAY+1).toISOString()}))).flat();
 const lag=C.propagation(rows,'US:AAPL','news','social',now);assert.equal(lag.stable,true);assert.equal(lag.qualified,false); // Synchronous series are not evidence of transmission.
 assert.equal(C.propagation(rows,'US:AAPL','news','news',now).qualified,false);
 rows[0].coverage='changed';assert.equal(C.propagation(rows,'US:AAPL','news','social',now).qualified,false);
});

test('phone author metadata, immutable revisions and portfolio-specific drafts persist',()=>{
 const {storage}=fixture(),w=require('../legacy/miniprogram/services/workspace'),books=require('../legacy/miniprogram/services/portfolio_books'),service=require('../legacy/miniprogram/services/portfolio_research');
 w.saveAccount({cash:0,owner:'Analyst',strategy:'Growth',benchmark:'US:SPY',top5_limit:70});assert.equal(w.read().account.owner,'Analyst');assert.equal(w.read().account.top5_limit,70);
 storage.set(books.key('signal.portfolio-research.v1'),{histories:{'US:AAPL':{points:points()},'US:SPY':{points:points()}},events:[event()]});
 const first=service.freeze('US:AAPL',judgment),second=service.freeze('US:AAPL',{...judgment,parent_id:first.id,note:'Revision'});
 assert.equal(second.version,2);assert.notEqual(first.id,second.id);assert.equal(service.read().records[0].note,judgment.note);assert.throws(()=>service.freeze('US:AAPL',{...judgment,parent_id:'unknown'}));
 const page=loadPage('portfolio-research');page.onShow();page.input({currentTarget:{dataset:{key:'note'}},detail:{value:'Device draft'}});page.onHide();
 const reopened=loadPage('portfolio-research');assert.equal(reopened.data.note,'Device draft');assert.equal(reopened.data.author,'Analyst');
 assert.throws(()=>w.saveAccount({cash:0,top5_limit:101}));
});

test('phone daily parser keeps raw OHLC and independent adjusted close',()=>{
 fixture();const q=require('../legacy/miniprogram/services/quotes');
 const timestamps=points(3).map(p=>Math.floor(Date.parse(p.time)/1000));
 const payload={chart:{error:null,result:[{meta:{symbol:'AAPL',currency:'USD',dataGranularity:'1d',regularMarketPrice:100,regularMarketTime:timestamps[2]},timestamp:timestamps,indicators:{quote:[{open:[100,100,100],high:[101,101,101],low:[99,99,99],close:[100,100,100],volume:[100,100,100]}],adjclose:[{adjclose:[50,50,50]}]}}]}};
 const chart=q.parseYahoo(payload,'US:AAPL','daily');assert.equal(chart.points[2].close,100);assert.equal(chart.points[2].adjusted_close,50);
});
