const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const C = require('../src/quant_news_monitor/ui/investment_core');
const source = fs.readFileSync('src/quant_news_monitor/ui/investment.js','utf8');

test('plan omits the scenario column and saving other fields preserves existing assumptions', async () => {
  const plan = C.emptyPlan();
  plan.targets = [{key:'CN:600000',name:'Test',category:'Stock',amount:100,shock_pct:-20,reference_price:10,reference_date:'2026-10-29'}];
  const tables=[],root={innerHTML:'',querySelector:()=>({})};
  let saved;
  const context=vm.createContext({C,plan,root,actualRows:()=>[],ledgerRows:()=>[],
    current:()=>({plan,version:1}),toolbar:()=>'',field:()=>'',icon:()=>'',esc:String,num:String,money:v=>`<td>${v}</td>`,sortHeader:label=>label,sortPlanRows:()=>{},
    table:(headers,rows)=>{tables.push({headers:Array.from(headers),rows:Array.from(rows)});return '';},
    formValue:()=>({name:'Updated',budget:'1000',cash_target:'0',as_of:'2026-10-29',amount_0:'200',price_0:'11',date_0:'2026-10-29'}),
    save:async p=>{saved=p;}});
  vm.runInContext(source.slice(source.indexOf('  function renderPlan('),source.indexOf('  const tradeNames=')),context);
  vm.runInContext('renderPlan(plan)',context);
  assert.equal(tables[0].headers.length,5);
  assert.ok(!tables[0].headers.includes('情景涨跌 %'));
  assert.doesNotMatch(tables[0].rows[0],/shock_/);
  assert.equal((tables[0].rows[0].match(/<td/g)||[]).length,5);
  vm.runInContext(source.slice(source.indexOf('  async function submit('),source.indexOf('  for(const surface of [root,research])')),context);
  await vm.runInContext("submit({dataset:{form:'budget'}})",context);
  assert.equal(saved.targets[0].shock_pct,-20);
  assert.equal(saved.targets[0].amount,200);
  assert.equal(saved.targets[0].reference_price,11);
  assert.equal(plan.targets[0].amount,100);
});
