const C=require('./investment_core');
const KEY='stock.investment.plans.v1';
const books=require('./portfolio_books');
function read(){const value=wx.getStorageSync(books.key(KEY));if(!value)return [];
  if(!Array.isArray(value)||value.length>20)throw new Error('配置方案存储异常，请先导出备份');
  return value.map(row=>({plan:C.validatePlan(row.plan),version:row.version}));}
function save(plan,baseVersion=0){const p=C.validatePlan(plan),rows=read(),old=rows.find(r=>r.plan.id===p.id);
  if((old?old.version:0)!==baseVersion)throw new Error('方案已改变，请重新打开');
  const result={plan:p,version:baseVersion+1},updated=[result,...rows.filter(r=>r.plan.id!==p.id)];
  if(updated.length>20||require('./validation').bytes(JSON.stringify(updated))>800000)throw new Error('方案存储接近上限，请先导出备份再整理');
  wx.setStorageSync(books.key(KEY),updated);return result;}
function parse(content){const data=JSON.parse(content);if(!data||data.format!=='stock-investment-plan')throw new Error('请选择桌面导出的 STock 配置方案 JSON');return C.validatePlan(data.plan);}
function importPlan(plan){const old=read().find(r=>r.plan.id===plan.id);if(old)return {...old,already_imported:true};return save(plan);}
module.exports={read,save,parse,importPlan,core:C};
