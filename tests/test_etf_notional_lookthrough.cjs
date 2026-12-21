const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
test('leveraged notional exposure does not inflate portfolio asset values',()=>{
 const positions=[{market:'US',symbol:'SOXL',value:100},{market:'US',symbol:'AMD',value:50}];
 const funds={SOXL:{weight_basis:'notional_exposure',as_of:'2026-11-27',holdings:[{key:'US:AMD',name:'AMD',type:'stock',weight:65},{name:'swap',type:'swap',weight:235},{name:'cash',type:'cash',weight:85}]}};
 const result=C.lookthrough(positions,funds);
 assert.equal(result.rows.reduce((sum,row)=>sum+row.value,0),50);
 assert.equal(result.rows.find(row=>row.target==='US:AMD').value,50);
 assert.equal(result.rows.find(row=>row.target==='US:SOXL'),undefined);
 assert.equal(result.complete,false);assert.equal(result.dates[0].as_of,'2026-11-27');
});
test('ETN reference basket is retained as product and never assigned stock overlap',()=>{
 const positions=[{market:'US',symbol:'GDXU',value:100},{market:'US',symbol:'GDX',value:200}];
 const holdings=[{key:'US:A',type:'stock',weight:100}];
 const funds={GDXU:{weight_basis:'index_reference',holdings},GDX:{holdings}};
 const result=C.lookthrough(positions,funds);
 assert.equal(result.rows.reduce((sum,row)=>sum+row.value,0),200);
 assert.equal(result.rows.find(row=>row.target==='US:A').value,200);
 assert.equal(result.pairs[0].overlap,null);
 assert.match(result.unknown[0],/未解析/);
});
test('known swap exposure finds shared company without collateral or multiplying leverage twice',()=>{
 const positions=[{market:'US',symbol:'SOXL',value:100,amount:100},{market:'US',symbol:'INTW',value:100,amount:100}];
 const funds={SOXL:{weight_basis:'notional_exposure',as_of:'2026-11-27',risk_incomplete:true,
  holdings:[{name:'cash',type:'cash',weight:85}],risk_holdings:[{key:'US:INTC',name:'Intel',type:'stock',weight:10},{key:'INDEX:ICESEMIT',name:'Index swap',type:'index',weight:290}]},
  INTW:{weight_basis:'notional_exposure',as_of:'2026-11-25',holdings:[{name:'cash',type:'cash',weight:100}],risk_holdings:[{key:'US:INTC',name:'Intel',type:'stock',weight:200}]}};
 const result=C.lookthrough(positions,funds);
 assert.equal(result.overlaps.length,1);assert.equal(result.overlaps[0].target,'US:INTC');
 assert.equal(result.overlaps[0].value,210);assert.equal(result.overlaps[0].weight,105);
 assert.equal(result.rows.length,2);assert.equal(result.complete,false);
 assert.equal(result.pairs[0].count,1);assert.equal(result.pairs[0].overlap,null);
 assert.match(result.pairs[0].reason,/杠杆/);
 const I=require('../src/quant_news_monitor/ui/investment_core');
 const actual=I.exposure(positions,Object.fromEntries(Object.entries(funds).map(([k,v])=>['US:'+k,v])));
 assert.equal(actual.total,200);assert.equal(actual.rows.find(r=>r.key==='US:INTC').total,210);
 assert.ok(actual.breakdown.every(r=>r.residual===null));
});
test('ETN risk basket remains at ETF level, missing issuer remains unknown, ordinary overlap needs same date',()=>{
 const result=C.lookthrough([{market:'US',symbol:'GDXU',value:100},{market:'US',symbol:'AIPO',value:100,asset_type:'stock'}],{
  GDXU:{weight_basis:'index_reference',risk_incomplete:true,risk_holdings:[{key:'US:GDX',name:'GDX',type:'fund',weight:232.53},{key:'US:GDXJ',name:'GDXJ',type:'fund',weight:67.47}]}});
 // GDX+GDXJ now roll up to 金矿 ETF on the research page too, as on the investment page.
  const gold=result.rows.find(r=>r.target==='US:GDX / US:GDXJ');
  assert.equal(gold.name,'金矿 ETF');assert.equal(gold.value,300);
  assert.deepEqual(gold.parts.map(r=>[r.target,r.value]),[['US:GDX',232.53],['US:GDXJ',67.47]]);
 assert.equal(result.overlaps.length,0);assert.equal(result.complete,false);
 assert.equal(result.pairs[0].overlap,null);assert.equal(result.pairs[0].count,null);
 assert.deepEqual(result.missingFunds,['US:AIPO']);
 const pos=['A','B'].map(symbol=>({market:'US',symbol,value:100}));
 const f={A:{as_of:'2026-11-27',holdings:[{key:'US:X',type:'stock',weight:100}]},B:{as_of:'2026-11-26',holdings:[{key:'US:X',type:'stock',weight:100}]}};
 assert.equal(C.lookthrough(pos,f).pairs[0].overlap,null);
 f.B.as_of=f.A.as_of;assert.equal(C.lookthrough(pos,f).pairs[0].overlap,100);
});
test('missing UI explains disclosure gap instead of showing zero overlap',()=>{
 const fs=require('node:fs'),vm=require('node:vm');
 const source=fs.readFileSync('src/quant_news_monitor/ui/portfolio_research.js','utf8');
 let html='';
 const ctx=vm.createContext({C,portfolio:{positions:[{market:'US',symbol:'AIPO',value:100}]},data:{funds:{}},riskBasis:'invested',
 namedFunds:x=>x,holdingLabel:String,esc:String,n:String,pct:String,source:()=>'',
 table:(heads,rows,empty)=>rows.length?rows.flat().join(' '):empty,
 document:{getElementById:()=>({set innerHTML(v){},insertAdjacentHTML:(where,v)=>{html+=v;}})}});
 vm.runInContext(source.slice(source.indexOf('  function renderExposure(){'),source.indexOf('  function setPortfolio('))+'\nrenderExposure();',ctx);
 assert.match(html,/底层数据未齐，暂不能判断重叠/);
 assert.doesNotMatch(html,/0 项已知重叠|缺少可用样本/);
 const mini=require('../legacy/miniprogram/services/etf');
 const derivative={weight_basis:'notional_exposure',holdings:[{key:'US:X',type:'stock',weight:300}]};
 assert.equal(mini.etfStatistics(derivative),null);assert.equal(mini.etfOverlap(derivative,derivative),null);
});
