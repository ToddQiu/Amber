const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const source=fs.readFileSync('src/quant_news_monitor/ui/investment.js','utf8');
test('plan sorting moves input nodes, handles numbers and blanks, and preserves target identity',()=>{
  const rows=[['B',100,2],['A',20,10],['C',null,null]].map(([name,amount,price],index)=>{
    const inputs={};
    for(const [prefix,value] of [['amount',amount],['price',price],['date',`2026-10-${10+index}`]])inputs[`[name="${prefix}_${index}"]`]={value:String(value??''),valueAsNumber:value??NaN};
    return {dataset:{planIndex:String(index),category:name},cells:[null,null,{dataset:{sortValue:index===2?'':String(index*10)}},{dataset:{sortValue:String(index)}}],
      inputs,querySelector:selector=>selector==='strong'?{textContent:name}:inputs[selector]};
  });
  const original=rows.slice(),body={rows,append(row){this.rows.splice(this.rows.indexOf(row),1);this.rows.push(row);}};
  const M={tab:'plan',planSort:{key:'',order:'desc'}};
  const ctx=vm.createContext({M,root:{querySelector:()=>body,querySelectorAll:()=>[]}});
  vm.runInContext(source.slice(source.indexOf('  function sortHeader('),source.indexOf('  function icon(')),ctx);
  const click=key=>vm.runInContext(`toggleSort({dataset:{sort:'${key}'}})`,ctx);
  click('amount');assert.deepEqual(body.rows,[original[0],original[1],original[2]]);
  click('amount');assert.deepEqual(body.rows,[original[1],original[0],original[2]]);
  original[0].inputs['[name="amount_0"]'].valueAsNumber=7;
  click('amount');click('amount');assert.equal(body.rows[0],original[0]);
  click('price');assert.deepEqual(body.rows,[original[1],original[0],original[2]]);
  click('name');assert.equal(body.rows[0],original[1]);
  click('date');assert.equal(body.rows[0],original[2]);
  click('actual');assert.equal(body.rows.at(-1),original[2]);
  assert.equal(original[0].inputs['[name="amount_0"]'].valueAsNumber,7);
  assert.equal(original[0].dataset.planIndex,'0');
});
