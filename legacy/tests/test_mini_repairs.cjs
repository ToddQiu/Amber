const test=require('node:test');
const assert=require('node:assert/strict');
const {fixture,loadPage}=require('./mini_harness.cjs');
function seedTencent(){wx.setStorageSync('signal.security-identities.v1',[{market:'HK',symbol:'0700.HK',currency:'HKD',name:'腾讯控股',source:'QA provider fixture'}]);}
function legacyTencent(w){const row={id:'legacy',name:'Tencent',market:'HK',symbol:'00700',currency:'USD',quantity:10,cost:80,manual_price:null};w.change(v=>v.positions.push(row));return row;}

test('Hong Kong leading-zero aliases request and match the same real instrument',()=>{
  fixture();const q=require('../miniprogram/services/quotes'),w=require('../miniprogram/services/workspace');
  seedTencent();
  for(const code of ['700','0700','00700','00700.HK'])assert.equal(q.ticker('HK:'+code),'0700.HK');
  assert.notEqual(q.ticker('HK:00700'),q.ticker('HK:07000'));
  w.savePosition({name:'Tencent',market:'HK',symbol:'00700',currency:'HKD',quantity:10,cost:80});
  const payload={chart:{result:[{meta:{symbol:'0700.HK',regularMarketPrice:100,regularMarketTime:Date.now()/1000,currency:'HKD'},indicators:{quote:[{}]}}]}};
  const {quote}=q.parseYahoo(payload,'HK:700');
  assert.equal(w.portfolio([quote]).rows[0].price,100);
  payload.chart.result[0].meta.symbol='7000.HK';
  assert.throws(()=>q.parseYahoo(payload,'HK:00700'),/主体/);
});

test('market selection updates currency in values and visible picker, without rewriting existing costs',()=>{
  fixture();const page=loadPage('editor',{kind:'position'});
  const index=page.data.fields.findIndex(row=>row.key==='market');
  for(const [market,currency]of [['HK','HKD'],['CN','CNY'],['KR','KRW'],['FUND','CNY'],['US','USD']]){
    page.select({currentTarget:{dataset:{index}},detail:{value:page.data.fields[index].options.findIndex(row=>row.value===market)}});
    assert.equal(page.values.currency,currency);
    const field=page.data.fields.find(row=>row.key==='currency');
    assert.equal(field.value,currency);assert.equal(field.type,'readonly');assert.equal(page.values.cost_currency,currency);
  }
  page.onUnload();
});

test('editing an existing position never changes its recorded cost currency implicitly',()=>{
  fixture();const w=require('../miniprogram/services/workspace');
  seedTencent();const row=legacyTencent(w);
  const page=loadPage('editor',{kind:'position',id:row.id}),index=page.data.fields.findIndex(field=>field.key==='market');
  page.select({currentTarget:{dataset:{index}},detail:{value:1}});
  assert.equal(page.values.currency,'HKD');assert.equal(page.values.cost_currency,'USD');assert.equal(page.values.cost,80);assert.equal(w.read().positions[0].currency,'USD');page.onUnload();
});

test('invalid new currency is rejected and existing mismatched costs are never silently converted',()=>{
  fixture();const w=require('../miniprogram/services/workspace');
  assert.throws(()=>w.savePosition({name:'Microsoft',market:'US',symbol:'MSFT',currency:'CNY',quantity:10,cost:80}),/币种/);
  seedTencent();const position=legacyTencent(w);
  assert.throws(()=>w.savePosition({...position,currency:'HKD',cost_currency:'USD'}),/换算率/);
  const result=w.portfolio([{market:'HK',symbol:'0700.HK',currency:'HKD',price:100,quote_status:'delayed'}]);
  assert.equal(result.rows[0].price,null);assert.equal(result.complete,false);
  assert.equal(w.read().positions[0].cost,position.cost);assert.equal(w.read().positions[0].currency,'USD');
  assert.match(result.rows[0].source,/币种/);
});
