const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
const fund=(weight_basis)=>({weight_basis,as_of:'2026-11-27',provenance:'发行商名义敞口或参考指数',holdings:[{key:'US:NVDA',symbol:'NVDA',name:'NVIDIA',type:'stock',weight:200},{key:'CASH:USD',type:'cash',weight:100}]});

test('notional and reference-index raw weights never become ordinary stock asset values',()=>{
  for(const basis of ['notional_exposure','index_reference']){
    const result=C.lookthrough([{market:'US',symbol:'SOXL',value:100},{market:'US',symbol:'INTW',value:50}],{SOXL:fund(basis),INTW:fund('net_assets')});
    assert.equal(result.rows.find(r=>r.target==='US:NVDA').value,100);
    assert.equal(result.pairs[0].overlap,null);
    assert.match(result.unknown.join(' '),/普通资产权重|实际持仓穿透/);
  }
});

test('ordinary funds still use issuer net asset weights and do not count outer value twice',()=>{
  const ordinary={as_of:'2026-11-27',weight_basis:'net_assets',holdings:[{key:'US:NVDA',symbol:'NVDA',type:'stock',weight:75},{key:'CASH:USD',type:'cash',weight:25}]};
  const result=C.lookthrough([{market:'US',symbol:'BUG',value:200}],{BUG:ordinary});
  assert.equal(result.rows.reduce((sum,row)=>sum+row.value,0),200);
  assert.equal(result.rows.find(r=>r.target==='US:NVDA').value,150);
  assert.equal(result.rows.find(r=>r.target==='US:BUG'),undefined);
});

test('ETF comparison does not present zero concentration or overlap for derivative/reference disclosures',()=>{
  const context=vm.createContext({document:{addEventListener(){}},instrumentName:r=>r.name||r.target,URL,URLSearchParams});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'),context);
  context.derivative=fund('notional_exposure');context.reference=fund('index_reference');context.ordinary=fund('net_assets');
  assert.equal(vm.runInContext('etfStatistics(derivative)',context),null);
  assert.equal(vm.runInContext('etfStatistics(reference)',context),null);
  assert.equal(vm.runInContext('etfOverlap(derivative,ordinary)',context),null);
  assert.equal(vm.runInContext('etfOverlap(reference,ordinary)',context),null);
  assert.match(vm.runInContext('etfAnalysis(derivative,null,"SOXL").facts[0]',context),/不适用/);
  assert.equal(vm.runInContext('etfCompareRows({SOXL:derivative,BUG:ordinary},{symbols:["SOXL","BUG"],filter:"all"})[0].weights.SOXL',context),undefined);
});
