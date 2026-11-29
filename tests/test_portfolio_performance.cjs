const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const asOf=Date.parse('2026-02-09T09:00:00Z');
function history(prices,dates){return {currency:'USD',source:'fixture adjusted',source_url:'https://example.test',points:prices.map((value,i)=>({time:dates[i],close:value,adjusted_close:value}))};}
const dates=['2025-12-31'];
for(let at=Date.parse('2026-01-02');at<=Date.parse('2026-02-06');at+=86400000){const day=new Date(at);if(day.getUTCDay()!==0&&day.getUTCDay()!==6)dates.push(day.toISOString().slice(0,10));}
const position=(symbol,value)=>({market:'US',symbol,name:symbol,currency:'USD',market_value_base:value});
const options={year:2026,asOf};
const close=(a,b)=>assert.ok(Math.abs(a-b)<1e-9,`${a} != ${b}`);

test('buy-and-hold uses the prior-year close, includes static cash, and does not rebalance',()=>{
 const a=dates.map((_,i)=>i===0?100:i===1?120:90),b=dates.map((_,i)=>i===0?100:i===1?80:130);
 const result=C.portfolioPerformance([position('A',60),position('B',20)],{cash_base:20},{'US:A':history(a,dates),'US:B':history(b,dates)},options);
 assert.equal(result.status,'available');assert.equal(result.from,'2025-12-31');close(result.path[1].value,1.08);close(result.path[2].value,1);
 close(result.annualReturn,0);close(result.maxDrawdown,(1/1.08-1)*100);close(result.cashWeight,.2);
 assert.equal(result.peakDate,'2026-01-02');assert.equal(result.troughDate,'2026-01-05');assert.equal(result.recoveryDate,null);
 const moves=[.08,1/1.08-1,...Array(result.samples-2).fill(0)],average=moves.reduce((a,b)=>a+b,0)/moves.length;
 close(result.volatility,Math.sqrt(moves.reduce((s,r)=>s+(r-average)**2,0)/(moves.length-1))*Math.sqrt(252)*100);
});

test('drawdown recovery is the first later recovery of the worst peak',()=>{
 const values=dates.map((_,i)=>i===0?100:i===1?110:i===2?80:i===3?100:111);
 const result=C.portfolioPerformance([position('A',100)],{cash_base:0},{'US:A':history(values,dates)},options);
 close(result.annualReturn,11);close(result.maxDrawdown,(80/110-1)*100);assert.equal(result.recoveryDate,dates[4]);
});

test('average correlation excludes diagonal and duplicate lots; true large returns stay included',()=>{
 let value=100;const a=dates.map((_,i)=>{if(i)value*=i===5?.4:i%2?1.015:.991;return value;});
 const result=C.portfolioPerformance([position('A',30),position('A',20),position('B',50)],{cash_base:0},{'US:A':history(a,dates),'US:B':history(a.map(x=>x*2),dates)},options);
 assert.equal(result.targets.length,2);assert.equal(result.totalPairs,1);assert.equal(result.validPairs,1);assert.equal(result.pairs[0].samples,dates.length-1);
 close(result.averageCorrelation,1);close(result.medianCorrelation,1);assert.equal(result.highPairs.length,1);assert.ok(result.maxDrawdown < -55);
});

test('missing holding, cash, adjustment or mismatched currency never get normalized out',()=>{
 const h=history(dates.map((_,i)=>100+i),dates),p=[position('A',50),position('B',50)];
 for(const [account,histories] of [[{cash_base:0},{'US:A':h}],[{cash_base:null},{'US:A':h,'US:B':h}],[{cash_base:0},{'US:A':h,'US:B':{...h,currency:'HKD'}}],[{cash_base:0},{'US:A':h,'US:B':{...h,points:h.points.map(row=>({...row,adjusted_close:null}))}}]]){
   const result=C.portfolioPerformance(p,account,histories,options);assert.equal(result.annualReturn,null);assert.equal(result.maxDrawdown,null);assert.equal(result.volatility,null);assert.ok(result.issues.length);
 }
});

test('annual coverage refuses missing prior-year anchor, stale end, long gap and future year',()=>{
 const h=history(dates.map((_,i)=>100+i),dates),p=[position('A',100)];
 for(const hist of [{...h,points:h.points.slice(1)},{...h,points:h.points.slice(0,3)},{...h,points:[h.points[0],...h.points.slice(-4)]}]){
   assert.equal(C.portfolioPerformance(p,{cash_base:0},{'US:A':hist},options).annualReturn,null);
 }
 assert.equal(C.portfolioPerformance(p,{cash_base:0},{'US:A':h},{...options,year:2027}).annualReturn,null);
});

test('export can simulate a separate common interval after a new listing',()=>{
 const h=history(dates.map((_,i)=>100+i),dates),other={...h,points:h.points.slice(4)};
 const result=C.portfolioPerformance([position('A',60),position('B',40)],{cash_base:0},{'US:A':h,'US:B':other},{...options,allowPartial:true});
 assert.equal(result.status,'partial');assert.equal(result.from,dates[4]);assert.equal(result.path[0].value,1);
 close(result.annualReturn,((100+dates.length-1)/104-1)*100);
});

test('constant returns have undefined correlation; missing dates match interval endpoints',()=>{
 const h=history(dates.map((_,i)=>100+i+Math.sin(i)),dates),flat=history(dates.map(()=>100),dates);
 const p=[position('A',50),position('B',50)],r=C.portfolioPerformance(p,{cash_base:0},{'US:A':h,'US:B':flat},options);
 assert.equal(r.averageCorrelation,null);assert.equal(r.validPairs,0);assert.match(r.pairs[0].reason,/无波动/);
 const gap=C.portfolioPerformance(p,{cash_base:0},{'US:A':h,'US:B':{...h,points:h.points.filter((_,i)=>i!==5)}},options);
 assert.equal(gap.pairs[0].samples,dates.length-3);close(gap.averageCorrelation,1);
});

test('the selected year alone enters correlation; future bars cannot change outcomes',()=>{
 const h=history(dates.map((_,i)=>100+i),dates),frozen=JSON.stringify(h),p=[position('A',100)];
 const original=C.portfolioPerformance(p,{cash_base:0},{'US:A':h},options);
 const future={...h,points:[...h.points,{time:'2026-03-01',close:999,adjusted_close:999}]};
 close(C.portfolioPerformance(p,{cash_base:0},{'US:A':future},options).annualReturn,original.annualReturn);
 assert.equal(JSON.stringify(h),frozen);
});

test('receivables enter total assets but stay separate from cash and invested weights',()=>{
 const p=[position('A',100)],a={cash_base:50,receivable_base:50};
 const m=C.portfolio(p,a);close(m.total,200);close(m.max,50);close(m.cash,25);
 close(C.portfolio(p,a,{},[],{basis:'invested'}).max,100);
 const h=history(dates.map((_,i)=>i?110:100),dates);
 const r=C.portfolioPerformance(p,a,{'US:A':h},options);
 close(r.path[0].value,1);close(r.annualReturn,5);close(r.cashWeight,.25);close(r.receivableWeight,.25);
 assert.equal(C.portfolio(p,{...a,receivable_base:null}).total,null);
});

test('payables reduce net asset denominator but never cash or securities weights',()=>{
 const p=[position('A',100)],a={cash_base:50,receivable_base:50,payable_base:100};
 const m=C.portfolio(p,a);close(m.total,100);close(m.max,100);close(m.cash,50);
 close(C.portfolio(p,a,{},[],{basis:'invested'}).max,100);
 const h=history(dates.map((_,i)=>i?110:100),dates);
 const r=C.portfolioPerformance(p,a,{'US:A':h},options);
 close(r.path[0].value,1);close(r.annualReturn,10);close(r.cashWeight,.5);close(r.payableWeight,1);
 assert.equal(C.portfolio(p,{...a,payable_base:null}).total,null);
});

test('GC007 keeps its principal weight without requiring or pricing rate history',()=>{
 const repo={market:'CN',symbol:'204007.SS',currency:'CNY',market_value_base:1500000};
 const h=history(dates.map((_,i)=>i===0?100:i===1?120:90),dates);
 const account={cash_base:500000,receivable_base:0,payable_base:0};
 const expected=C.portfolioPerformance([position('A',1000000)],{cash_base:2000000},{'US:A':h},options);
 for(const repoHistory of [undefined,{currency:'CNY',source:'rate quote',points:dates.map((d,i)=>({time:d,close:i+1,adjusted_close:i+1}))}]){
   const result=C.portfolioPerformance([position('A',1000000),repo],account,{'US:A':h,'CN:204007.SS':repoHistory},options);
   assert.equal(result.status,'available');assert.deepEqual(result.issues,[]);
   for(const field of ['annualReturn','maxDrawdown','volatility'])close(result[field],expected[field]);
   close(result.cashWeight,1/6);close(result.weights.find(r=>r.target==='CN:204007.SS').weight,.5);
   assert.equal(result.totalPairs,0);assert.equal(result.averageCorrelation,null);
   assert.match(result.method,/逆回购.*本金.*利息/);
 }
 // No fallback may silently drop an actual security's missing historical data.
 const missing=C.portfolioPerformance([repo,position('A',1000000)],account,{},options);
 assert.equal(missing.annualReturn,null);assert.match(missing.issues.join(' '),/年度行情/);
});

test('a repo-only principal simulation remains flat without fabricated market bars',()=>{
 const r=C.portfolioPerformance([{market:'CN',symbol:'204007.SS',currency:'CNY',market_value_base:1500000}],{cash_base:500000},{},options);
 assert.equal(r.status,'available');close(r.annualReturn,0);close(r.maxDrawdown,0);close(r.volatility,0);
 assert.equal(r.samples,0);assert.equal(r.averageCorrelation,null);
});
