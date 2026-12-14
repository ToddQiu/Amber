const {test} = require('node:test');
const assert = require('node:assert/strict');
const {summarize} = require('../src/quant_news_monitor/ui/portfolio_daily.js');

test('aggregate amounts, compound comparable daily returns, preserve zero, ignore closures',()=>{
  const days = [
    {date:'2026-12-01',state:'ok',amount:10,rate:10,benchmark:2,parts:{a:8,b:2}},
    {date:'2026-12-02',state:'closed'},
    {date:'2026-12-03',state:'ok',amount:-11,rate:-10,benchmark:-2,parts:{a:-11}},
    {date:'2026-12-04',state:'ok',amount:0,rate:0,benchmark:0,parts:{a:0}},
    {date:'2026-12-05',state:'pending'}
  ];
  const all = summarize(days);
  assert.equal(all.amount,-1);
  assert.ok(Math.abs(all.rate+1)<1e-10);
  assert.ok(Math.abs(all.benchmark+.04)<1e-10);
  assert.equal(all.count,3);
  assert.deepEqual(all.parts,{a:-3,b:2});
  assert.equal(all.gains,1); assert.equal(all.losses,1);
  assert.equal(all.to,'2026-12-04');
});
test('missing coverage is never a full return or a zero',()=>{
  const day = {state:'partial',amount:null,rate:null,gaps:['missing']};
  assert.equal(summarize([]).amount,null);
  assert.equal(summarize([day]).amount,null);
  const totals=summarize([day,{state:'ok',amount:40,rate:2,parts:{a:40}}]);
  assert.equal(totals.amount,40);
  assert.equal(totals.partial,1);
  assert.equal(totals.rate,null);
  assert.equal(totals.benchmark,null);
});
