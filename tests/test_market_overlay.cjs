const {test}=require('node:test');
const assert=require('node:assert/strict');
const {instrument,series,compare,stats,pairs,colorAt,loadCharts}=require('../src/quant_news_monitor/ui/market_overlay.js');
function quote(day,close) {
  return {date:'2026-12-'+String(day).padStart(2,'0'),close,open:close-1,high:close+2,low:close-2};
}
const set=(...values)=>({candles:values.map((v,i)=>quote(i+1,v))});
test('codes and markets normalize before deduplication',()=>{
  for(const [s,code] of [['00700','0700.HK'],['600000.SH','600000.SS'],['000333','000333.SZ'],['msft','MSFT'],['005930.KS','005930.KS']])
    assert.equal(instrument(s).symbol,code);
  assert.equal(instrument('005930','KR').symbol,'005930.KS');
  for(const s of ['','204007.SS','<img>','123456.HK','0000']) assert.throws(()=>instrument(s));
  assert.throws(()=>instrument('0700.HK','CN'));
});
test('moving averages use each market before the date intersection and respect warmup',()=>{
  const a=set(10,15,20,25,30), b=set(20,30,40,50,60);
  b.candles.splice(1,1);
  const rows=compare([a,b],false,2,3);
  assert.equal(rows.length,3);
  assert.deepEqual(rows[0].bars.map(b=>b.raw.value),[17.5,30]);
  assert.equal(rows[0].spread,0);
  assert.equal(compare([a,b],false,5,1).length,0);
});
test('weekly candles include the first open and last close with local high and low',()=>{
  const bars=series([quote(4,13),quote(1,12),quote(7,9),quote(2,19)],true,1);
  assert.equal(bars.size,2);
  const b=bars.get('2026-11-30');
  assert.deepEqual([b.open,b.high,b.low,b.close],[11,21,10,13]);
});
test('four securities on one scale and pair statistics exclude the baseline',()=>{
  const rows=compare([set(100,110,90),set(50,55,45),set(200,200,200),set(30,27,33)],false,1,3);
  assert.ok(Math.abs(rows[2].spread-20)<1e-8);
  assert.ok(Math.abs(rows[1].bars[0].high-12)<1e-8);
  assert.equal(stats(rows,0,1,1).overlap,100);
  assert.ok(Math.abs(stats(rows,0,1,1).corr-1)<1e-10);
  assert.equal(stats(rows,0,2,1).corr,null);
  assert.equal(stats(rows,0,2,1).overlap,0);
  assert.equal(stats(rows,0,2,10).overlap,100);
  assert.ok(stats(rows,0,3,1).gap<-19.99);
});
test('invalid bars never substitute zero and missing dates are not carried forward',()=>{
  const a=set(10,11,12), b=set(100,0,102);
  b.candles.push(quote(3,103));
  const rows=compare([a,b],false,1,1);
  assert.equal(rows.length,2);
  assert.equal(rows[1].bars[1].raw.close,103);
  assert.equal(stats(rows,0,1,1).date,'2026-12-03');
});
test('large comparisons keep all series and page each unique pair once',()=>{
  const list=Array.from({length:24},(_,i)=>set(100,101+i,100+i*2));
  const rows=compare(list,false,1,3);
  assert.equal(rows[2].bars.length,24);
  assert.equal(new Set(list.map((_,i)=>colorAt(i))).size,24);
  const all=list.flatMap((_,i)=>list.slice(i+1).map((_,j)=>[i,i+j+1]));
  for(const focus of [null,0,10,23]){
    const expected=focus===null?all:all.filter(p=>p.includes(focus));
    const actual=[];
    for(let page=0;page<Math.ceil(expected.length/20);page++){
      const {items,total}=pairs(list.length,focus,page,20);
      assert.equal(total,expected.length);
      actual.push(...items);
    }
    assert.deepEqual(actual,expected);
  }
});
test('bounded requests preserve order beyond four and report progress',async()=>{
  const list=Array.from({length:13},(_,i)=>i), progress=[];
  let active=0, peak=0;
  const result=await loadCharts(list,async n=>{
    peak=Math.max(peak,++active);
    await new Promise(resolve=>setImmediate(resolve));
    active--;
    return n;
  },done=>progress.push(done));
  assert.deepEqual(result,list);
  assert.equal(peak,4);
  assert.deepEqual(progress,[4,8,12,13]);
});
