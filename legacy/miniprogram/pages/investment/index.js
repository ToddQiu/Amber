const store=require('../../services/investment'),C=store.core,files=require('../../services/files'),w=require('../../services/workspace'),quotes=require('../../services/quotes');
const {numeric}=require('../../services/presentation');
const today=()=>{const d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');};
const uid=()=>Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,8);
const kinds=['deposit','withdraw','initial','buy','sell','dividend'];
Page({
  data:{tab:'plan',tabs:[{id:'plan',name:'配置计划'},{id:'trades',name:'方案流水'},{id:'exposure',name:'ETF 底层持仓'},{id:'research',name:'估值与复盘'}],plans:[],planIndex:0,p:null,error:'',today:today(),
    currencies:C.currencies,currencyIndex:0,researchIndex:-1,
    kinds:['入金','出金','期初持仓','买入','卖出','分红'],kindIndex:0,targetIndex:0,valuationIndex:0,scenarioIndex:0,scenarios:['中性','看多','看空'],v:{years:4},
    modes:['当前持仓','配置计划','方案账本'],modeIndex:0,query:'',page:0,pages:1,exposures:[],showArchived:false,decisions:['待核验','有条件看多','中性','有条件看空','原判断失效','打新资格核对'],decisionIndex:0},
  onLoad(options){this.setData({tab:['plan','trades','exposure','research'].includes(options.tab)?options.tab:'plan'});},
  onShow(){this.reload();},
  guard(action){try{action();this.setData({error:''});}catch(e){this.setData({error:e.message});}},
  reload(){this.guard(()=>{this.rows=store.read();const rows=this.rows.filter(r=>this.data.showArchived||!r.plan.archived);let index=rows.findIndex(r=>r.plan.id===this.currentId);if(index<0)index=0;
    const row=rows[index];this.currentId=row?.plan.id;this.current=row;this.setData({plans:rows.map(r=>({id:r.plan.id,name:r.plan.name+(r.plan.archived?' · 已归档':'')})),planIndex:index,p:row?C.clone(row.plan):null});this.render();});},
  render(){const p=this.data.p;if(!p){this.setData({targets:[],exposures:[]});return;}const book=C.ledger(p),summary=w.portfolio(quotes.readQuotes());
    const reference=t=>{const q=quotes.readQuotes().find(r=>C.key(r.market,r.symbol)===t.key&&r.currency===t.currency);return q?.price>0?q.price:t.reference_date&&t.reference_price>0?t.reference_price:null;};
    const actual=summary.rows.map(r=>({...r,amount:p.currency==='CNY'?r.cny_value:r.currency===p.currency?r.market_value:null,is_etf:!!p.funds[C.key(r.market,r.symbol)]||!!p.targets.find(t=>t.key===C.key(r.market,r.symbol))?.is_etf||r.market==='FUND'}));
    const positions=book.positions.map(r=>({...r,amount:reference(r)==null?null:r.quantity*reference(r)}));
    const existing=w.read().funds,allFunds={};for(const fund of Object.values(existing)){const market=/^\d{6}/.test(fund.symbol)?'CN':'US';allFunds[C.key(market,fund.symbol)]={...fund,market};}
    const result=C.exposure([actual,p.targets,positions][this.data.modeIndex],{...allFunds,...p.funds},this.data.modeIndex===1?p.budget:null);
    const found=result.rows.filter(r=>(r.name+' '+r.key).toLowerCase().includes(this.data.query.toLowerCase()));const pages=Math.max(1,Math.ceil(found.length/30)),page=Math.min(this.data.page,pages-1);
    const stress=C.stress(p),vTarget=p.targets[Math.min(this.data.valuationIndex,p.targets.length-1)],scenario=['base','bull','bear'][this.data.scenarioIndex];
    const valuation=p.valuations.find(v=>v.target===vTarget?.key&&v.scenario===scenario)||{years:4};
    this.setData({currencyIndex:C.currencies.indexOf(p.currency),targets:p.targets.map(r=>({...r,actual:numeric(actual.find(a=>C.key(a.market,a.symbol)===r.key)?.amount),budgetText:numeric(r.amount)})),
      accounts:book.accounts.map(r=>({...r,cashText:numeric(r.cash),fundingText:numeric(r.net_funding),realizedText:numeric(r.realized)})),
      lots:positions.map(r=>({...r,valueText:numeric(r.amount),costText:numeric(r.average_cost),pnlText:numeric(r.amount==null?null:r.amount-r.cost_amount)})),
      trades:p.trades.slice().reverse().map(r=>({...r,kindLabel:this.data.kinds[kinds.indexOf(r.kind)]})),
      exposures:found.slice(page*30,page*30+30).map(r=>({...r,directText:numeric(r.direct),indirectText:numeric(r.indirect),totalText:numeric(r.total),pctText:numeric(r.pct),sourcesText:r.sources.map(s=>s.fund+' · '+s.as_of+' · '+numeric(s.amount)).join('\n')})),
      breakdown:result.breakdown.map(r=>({...r,residualText:numeric(r.residual)})),missing:result.missing,page,pages,exposureCount:found.length,
      stressText:numeric(stress.pnl),stressComplete:stress.complete,knownStress:numeric(stress.known_pnl),unallocated:numeric(p.budget-p.cash_target-p.targets.reduce((s,r)=>s+r.amount,0)),
      v:valuation,valuationRows:p.valuations.map(r=>{const t=p.targets.find(t=>t.key===r.target),v=C.valuation(r,reference(t));return {...r,name:t.name,scenarioName:{base:'中性',bull:'看多',bear:'看空'}[r.scenario],valueText:numeric(v.value),upsideText:numeric(v.upside)};}),reviews:p.reviews.slice().reverse()});},
  save(plan){const row=store.save(plan,this.current?.version||0);this.currentId=row.plan.id;this.reload();wx.showToast({title:'已保存到本机',icon:'none'});},
  choosePlan(e){this.currentId=this.data.plans[Number(e.detail.value)].id;this.reload();},
  switchSection(e){this.setData({tab:e.currentTarget.dataset.id});this.guard(()=>this.render());},
  archiveToggle(){this.setData({showArchived:!this.data.showArchived});this.reload();},
  archive(){const p=C.clone(this.data.p);wx.showModal({title:p.archived?'恢复方案？':'归档方案？',content:'不影响当前个人持仓。归档后可以恢复。',success:r=>{if(r.confirm)this.guard(()=>{p.archived=!p.archived;this.setData({showArchived:true});this.save(p);});}});},
  addPlan(){this.guard(()=>{this.current=null;this.save(C.emptyPlan());this.setData({tab:'plan'});});},
  import(){files.choose(['json'],content=>{const p=store.parse(content);wx.showModal({title:'导入独立配置方案？',content:p.name+' · '+p.targets.length+' 个标的 · '+Object.keys(p.funds).length+' 只 ETF。不会修改本手机现有持仓和本金。',success:r=>{if(r.confirm)this.guard(()=>{const saved=store.importPlan(p);this.currentId=saved.plan.id;this.reload();wx.showToast({title:saved.already_imported?'已有该方案，未覆盖':'导入完成',icon:'none'});});}});});},
  export(){this.guard(()=>files.exportFile('STock-investment-plan.json',JSON.stringify({format:'stock-investment-plan',plan:C.validatePlan(this.data.p)},null,2)));},
  editTarget(e){const {index,field}=e.currentTarget.dataset;this.setData({['p.targets['+index+'].'+field]:e.detail.value});},
  currency(e){if(!this.data.p.targets.length&&!this.data.p.trades.length)this.setData({'p.currency':C.currencies[Number(e.detail.value)],currencyIndex:Number(e.detail.value)});},
  toggleResearch(e){const i=Number(e.currentTarget.dataset.index);this.setData({researchIndex:this.data.researchIndex===i?-1:i});},
  saveBudget(e){this.guard(()=>{const p=C.clone(this.data.p);Object.assign(p,e.detail.value);this.save(C.validatePlan(p));});},
  addTarget(e){this.guard(()=>{const v=e.detail.value,p=C.clone(this.data.p),parts=v.key.toUpperCase().trim().split(':'),key=C.key(parts[0],parts[1]);p.targets.push({key,market:parts[0],symbol:key.split(':')[1],name:v.name,currency:p.currency,category:v.category,amount:C.number(v.amount,'目标金额'),is_etf:v.is_etf===true,reference_price:null,reference_date:'',shock_pct:null});p.research.push({target:key,name:v.name,business:'',thesis:'',risks:'',original_rating:'',as_of:'',source_url:'',review:''});this.save(p);});},
  choose(e){this.setData({[e.currentTarget.dataset.key]:Number(e.detail.value)});this.guard(()=>this.render());},
  trade(e){this.guard(()=>{const v=e.detail.value,p=C.clone(this.data.p);p.trades.push({...v,id:uid(),date:this.data.today,kind:kinds[this.data.kindIndex],target:p.targets[this.data.targetIndex]?.key||'',currency:p.currency,
    fee:C.number(v.fee,'费用'),quantity:C.number(v.quantity,'数量',true),price:C.number(v.price,'价格',true),amount:C.number(v.amount,'金额',true)});this.save(p);});},
  tradeDate(e){this.setData({today:e.detail.value});},
  deleteTrade(e){const id=e.currentTarget.dataset.id;wx.showModal({title:'删除流水并重新核算？',content:'如果导致后续现金不足或超额卖出，将拒绝删除。',success:r=>{if(r.confirm)this.guard(()=>{const p=C.clone(this.data.p);p.trades=p.trades.filter(t=>t.id!==id);this.save(p);});}});},
  searchExposure(e){this.setData({query:e.detail.value,page:0});this.guard(()=>this.render());},
  paginate(e){this.setData({page:Math.max(0,this.data.page+Number(e.currentTarget.dataset.step))});this.guard(()=>this.render());},
  valuation(e){this.guard(()=>{const v=e.detail.value,p=C.clone(this.data.p),target=p.targets[this.data.valuationIndex]?.key,scenario=['base','bull','bear'][this.data.scenarioIndex];
    const row={...v,target,scenario,eps:C.number(v.eps,'EPS',true),growth:C.number(v.growth,'增长率',true,-99.99,1000),pe:C.number(v.pe,'PE',true),discount:C.number(v.discount,'折现率',true),dividends:C.number(v.dividends,'分红现值',true),years:C.number(v.years,'年数')};p.valuations=p.valuations.filter(r=>r.target!==target||r.scenario!==scenario);p.valuations.push(row);this.save(p);});},
  research(e){this.guard(()=>{const p=C.clone(this.data.p),i=Number(e.currentTarget.dataset.index);Object.assign(p.research[i],e.detail.value);this.save(p);});},
  review(e){this.guard(()=>{const p=C.clone(this.data.p);p.reviews.push({...e.detail.value,id:uid(),date:this.data.today,target:'',decision:this.data.decisions[this.data.decisionIndex]});this.save(p);});},
  onShareAppMessage(){return {title:'STock · 市场研究',path:'/pages/overview/index'};}
});
