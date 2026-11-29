const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function setup(){
  const nodes=new Map(), calls=[];
  const ctx={};
  for(const method of ['setTransform','fillRect','fillText','beginPath','moveTo','lineTo','stroke','save','restore','setLineDash','clearRect'])ctx[method]=(...args)=>calls.push({method,args});
  const node=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,clientWidth:600,attrs:{},getContext:()=>ctx,setAttribute(k,v){this.attrs[k]=v;}});return nodes.get(id);};
  const context=vm.createContext({window:{devicePixelRatio:1},document:{getElementById:node,addEventListener(){}},
    state:{portfolioChartMode:'daily'},getComputedStyle:()=>({fontFamily:'KaiTi'}),portfolioChartDateLabel:entry=>entry.date});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/chart_tools.js','utf8'),context);
  return {tools:context.window.StockChartTools,node,calls};
}
test('premium uses the quote-currency FX direction and share ratio, not raw prices',()=>{
  const {tools}=setup();
  assert.equal(tools.calculatePremium(12,10,1,1.2).pct,0);
  assert.equal(tools.calculatePremium(24,100,0.1,2).equivalent,20);
  assert.ok(Math.abs(tools.calculatePremium(24,100,0.1,2).pct-20)<1e-10);
  for(const invalid of [null,undefined,NaN,Infinity,0,-1,'2'])assert.throws(()=>tools.calculatePremium(24,100,invalid,2));
});
test('subcharts use the same visible window and cursor index as price candles',()=>{
  const {tools,node,calls}=setup();
  const geometry={offset:2,entries:[{date:'D3'},{date:'D4'}],left:78,right:584,xAt:i=>150+i*200};
  const data={technical:{oscillators:{rsi14:[null,null,35,66],dif:[null,null,1,2],dea:[null,null,.5,1],histogram:[null,null,.5,1]}}};
  tools.draw({_portfolioChartGeometry:geometry},data,0);
  assert.match(node('chart-rsi').attrs['aria-label'],/D3.*35.00/);
  assert.match(node('chart-macd').attrs['aria-label'],/D3.*DIF 1.00.*DEA 0.50/);
  assert.ok(calls.some(c=>c.method==='fillRect'&&c.args[2]<10));
  tools.draw({_portfolioChartGeometry:geometry},data,null);
  assert.match(node('chart-rsi').attrs['aria-label'],/D4.*66.00/);
});
test('unwarmed indicators are not drawn as a fabricated zero',()=>{
  const {tools,node,calls}=setup();
  tools.draw({_portfolioChartGeometry:{offset:0,entries:[{date:'D1'}],left:78,right:584,xAt:()=>150}},
    {technical:{oscillators:{rsi14:[null],dif:[null],dea:[null],histogram:[null]}}},null);
  assert.match(node('chart-macd').attrs['aria-label'],/DIF --/);
  assert.ok(calls.some(c=>c.method==='fillText'&&c.args[0].includes('样本不足')));
});
