const api=require('../../services/api');
const w=require('../../services/workspace');
const nav=require('../../services/navigation');
const ref=require('../../static/research_reference');
const etf=require('../../services/etf');
const etfLive=require('../../services/etf_live');
const files=require('../../services/files');
const {dateTime,numeric,catalog}=require('../../services/presentation');
const TABS=[['cards','公司与策略'],['etf','ETF 对比'],['earnings','财报中心'],
  ['forecasts','前向记录'],['inputs','来源与验证'],['stats','验证统计']].map(([key,label])=>({key,label}));
const VALIDATION_KEYS=['forecasts','inputs','stats'];
const RESEARCH_TABS=TABS.filter(row=>!VALIDATION_KEYS.includes(row.key));
const VALIDATION_TABS=TABS.filter(row=>['forecasts','inputs'].includes(row.key));
const COMPANY_TABS=[{key:'cards',label:'研究策略'},{key:'landscape',label:'AI 公司库 · 25'}];
const LABELS={pending:'等待结果',evaluated:'已核对',missing:'到期缺少报价'};
const FILTERS=['stanceIndex','fundIndex','holdingType','holdingSort','overlapType','layerIndex','entityIndex','daysIndex','scopeIndex','sortIndex'];
Page({
  backtest(){nav.go('/pages/backtest/index');},
  portfolioResearch(){require('../../services/navigation').go('/pages/portfolio-research/index');},
  investment(){require('../../services/navigation').go('/pages/investment/index?tab=research');},
  data:{tabs:RESEARCH_TABS,title:'研究复盘',inValidation:false,companyTabs:COMPANY_TABS,tab:'cards',tabIndex:0,query:'',error:'',loading:false,rows:[],page:0,pageSize:30,total:0,pages:1,stanceIndex:0,
    stances:['全部判断','看多','中性','看空'],fundSymbols:etf.etfSymbols,etfDraft:etf.etfSymbols.join(', '),etfStatus:'',fundIndex:0,holdingTypes:['全部项目','股票','现金 / 期货 / 其他'],holdingType:0,
    holdingSorts:['权重从高到低','权重从低到高','公司名称','原始顺序'],holdingSort:0,overlapTypes:['共同持仓','股票并集','仅一只持有'],overlapType:0,
    layerIndex:0,entityIndex:0,layers:['全部产业角色',...Object.values(ref.landscape.layers)],entities:['全部机构类型',...Object.values(ref.landscape.entities)],
    daysIndex:1,days:['未来 7 天','未来 30 天','未来 90 天','全部（含待更新）'],importDate:'',financialSymbol:'',financialIndex:0,financialNames:[],financialSymbols:[],financial:null,
    scopes:['热门与高成交额','我的持仓','我的关注'],scopeIndex:0,sorts:['日期从近到远','成交额从高到低','名称'],sortIndex:0},
  onLoad(){this.queries={};try{const saved=wx.getStorageSync('signal.research.preferences')||{};
    const values={};if([...TABS,...COMPANY_TABS].some(row=>row.key===saved.tab))values.tab=saved.tab;
    if(saved.tab==='fundamentals')values.tab='earnings';
    if(typeof saved.financialSymbol==='string'&&/^[A-Z0-9][A-Z0-9.-]{0,19}$/.test(saved.financialSymbol))values.financialSymbol=saved.financialSymbol;
    if(Array.isArray(saved.fundSymbols)){try{values.fundSymbols=etf.parseEtfSelection(saved.fundSymbols.join(','));values.etfDraft=values.fundSymbols.join(', ');this.setData(values);}catch(_){/* Invalid saved selection keeps defaults. */}}
    for(const key of FILTERS){const range={stanceIndex:'stances',fundIndex:'fundSymbols',holdingType:'holdingTypes',holdingSort:'holdingSorts',overlapType:'overlapTypes',layerIndex:'layers',entityIndex:'entities',daysIndex:'days',scopeIndex:'scopes',sortIndex:'sorts'}[key];
      if(Number.isInteger(saved[key])&&saved[key]>=0&&saved[key]<this.data[range].length)values[key]=saved[key];}
    for(const tab of [...TABS,...COMPANY_TABS])if(saved.queries&&typeof saved.queries[tab.key]==='string')this.queries[tab.key]=saved.queries[tab.key].slice(0,100);
    if(saved.tab==='fundamentals'&&typeof saved.queries?.fundamentals==='string'&&!this.queries.earnings)this.queries.earnings=saved.queries.fundamentals.slice(0,100);
    values.query=this.queries[values.tab||this.data.tab]||'';this.setData(values);
  }catch(_){wx.showToast({title:'未读取到筛选记忆，研究记录未改变',icon:'none'});}},
  remember(){this.queries[this.data.tab]=this.data.query;const saved={tab:this.data.tab,queries:this.queries,fundSymbols:this.data.fundSymbols,financialSymbol:this.data.financialSymbol};for(const key of FILTERS)saved[key]=this.data[key];
    try{wx.setStorageSync('signal.research.preferences',saved);}catch(_){wx.showToast({title:'筛选记忆保存失败',icon:'none'});}},
  onShow(){this.visible=true;this.setData({loading:false});try{
    const validationTab=nav.takeValidationTab();if(validationTab){this.remember();this.setData({tab:validationTab,query:this.queries[validationTab]||'',page:0});this.remember();}
    const target=nav.takeResearchTarget();if(target){this.remember();this.setData({tab:'cards',query:target,stanceIndex:0,page:0});this.remember();}
    w.advance((((api.cached('market')||{}).data)||{}).assets||[]);this.render();this.schedule();if(['cards','forecasts','stats','etf'].includes(this.data.tab))this.refresh();}catch(error){this.setData({error:error.message});}},
  onHide(){this.visible=false;this.requestId=(this.requestId||0)+1;clearInterval(this.timer);},onUnload(){this.onHide();},
  schedule(){clearInterval(this.timer);if(this.visible&&['forecasts','stats'].includes(this.data.tab))this.timer=setInterval(()=>this.refresh(),60000);},
  onPullDownRefresh(){return this.refresh().finally(()=>wx.stopPullDownRefresh());},
  async refresh(){if(this.data.loading)return;const requestId=this.requestId=(this.requestId||0)+1;this.setData({loading:true,error:''});
    try{if(this.data.tab==='etf')await this.loadEtfs(requestId);else if(['forecasts','stats'].includes(this.data.tab)){const result=await api.snapshot('market');w.advance(result.data.assets);}else if(safeNetworkTab(this.data.tab))await api.snapshot('research');
      else wx.showToast({title:'日期快照已重新读取；导入可更新本地资料',icon:'none'});
      if(this.visible&&requestId===this.requestId)this.render();}catch(error){if(this.visible&&requestId===this.requestId)this.setData({error:error.message});}
    finally{if(this.visible&&requestId===this.requestId)this.setData({loading:false});}},
  chooseTab(event){const tab=this.data.tabs[Number(event.detail.value)];if(tab)this.tabChange({currentTarget:{dataset:{key:tab.key}}});},
  tabChange(event){const tab=event.currentTarget.dataset.key==='fundamentals'?'earnings':event.currentTarget.dataset.key;if(![...TABS,...COMPANY_TABS].some(row=>row.key===tab))return;
    this.requestId=(this.requestId||0)+1;this.remember();this.setData({tab,page:0,query:this.queries[tab]||'',error:'',loading:false});this.remember();this.render();this.schedule();
    if(['cards','forecasts','stats','inputs','etf'].includes(tab))this.refresh();},
  etfInput(event){this.setData({etfDraft:event.detail.value});},
  etfApply(){try{const symbols=etf.parseEtfSelection(this.data.etfDraft);if(symbols.join(',')===this.data.fundSymbols.join(','))return;
    this.requestId=(this.requestId||0)+1;this.setData({fundSymbols:symbols,fundIndex:0,page:0,loading:false,error:''});this.remember();this.render();this.refresh();
  }catch(error){this.setData({error:error.message});}},
  async loadEtfs(requestId){const queue=this.data.fundSymbols.slice();this.etfRemote=this.etfRemote||{};this.setData({etfStatus:'正在读取公开行情…'});
    const worker=async()=>{while(queue.length&&requestId===this.requestId&&this.visible){const symbol=queue.shift();
      try{const value=await etfLive.load(symbol);if(requestId!==this.requestId||!this.visible)return;this.etfRemote[symbol]=value;}
      catch(error){if(requestId!==this.requestId||!this.visible)return;this.etfRemote[symbol]={...(this.etfRemote[symbol]||etfLive.cached(symbol)),warning:'行情未更新：'+error.message};}
      this.render();}};
    await Promise.all([worker(),worker()]);if(requestId===this.requestId&&this.visible)this.setData({etfStatus:'分析已更新；持仓按本机快照，导入文件可更新。'});},
  queryChange(event){this.setData({query:event.detail.value.slice(0,100),page:0});this.remember();this.render();},
  pickerChange(event){const key=event.currentTarget.dataset.key,choices={stanceIndex:this.data.stances,fundIndex:this.data.fundSymbols,
    holdingType:this.data.holdingTypes,holdingSort:this.data.holdingSorts,overlapType:this.data.overlapTypes,layerIndex:this.data.layers,
    entityIndex:this.data.entities,daysIndex:this.data.days,scopeIndex:this.data.scopes,sortIndex:this.data.sorts};
    const index=Number(event.detail.value);if(!choices[key]||!choices[key][index])return;this.setData({[key]:index,page:0});this.remember();this.render();},
  dateChange(event){this.setData({importDate:event.detail.value});},
  paginate(event){this.setData({page:Math.max(0,this.data.page+Number(event.currentTarget.dataset.step))});this.render();if(wx.pageScrollTo)wx.pageScrollTo({selector:'#research-results',duration:200});},
  render(){
    const s=this.data,query=s.query.toLowerCase(),store=w.read(),match=row=>JSON.stringify(row).toLowerCase().includes(query);
    const inValidation=VALIDATION_KEYS.includes(s.tab),tabs=inValidation?VALIDATION_TABS:RESEARCH_TABS,title=inValidation?'回测系统':'研究复盘';
    this.setData({tabs,title,inValidation});wx.setNavigationBarTitle({title});
    const funds={...ref.funds,...store.funds};let rows=[],extra={};
    if(s.tab==='cards')rows=[...w.cards().map(row=>({...row,private:true})),...((((api.cached('research')||{}).data||{}).items)||[]).map(row=>({...row,private:false}))]
      .filter(match).filter(row=>!s.stanceIndex||row.stance===['all','bullish','neutral','bearish'][s.stanceIndex])
      .map(row=>({...row,kind:'card',brief:row.business||row.facts,subtitle:(w.STANCES[row.stance]||'待核验')+' · '+(row.private?'手机研究 v'+row.version:'公开资料')+' · '+(row.data_as_of||'资料日期未填')}));
    if(s.tab==='landscape')rows=ref.landscape.companies.filter(match)
      .filter(row=>!s.layerIndex||row.layers.includes(Object.keys(ref.landscape.layers)[s.layerIndex-1]))
      .filter(row=>!s.entityIndex||row.entity===Object.keys(ref.landscape.entities)[s.entityIndex-1])
      .map(row=>({...row,kind:'company',brief:row.business,subtitle:ref.landscape.entities[row.entity]+' · '+(row.ticker||'非交易标的')+' · '+ref.landscape.reviewed_at}));
    if(s.tab==='etf'){
      const symbols=s.fundSymbols,symbol=symbols[s.fundIndex],fund=funds[symbol],remote=key=>(this.etfRemote||{})[key]||etfLive.cached(key)||{};
      extra.etfCards=symbols.map(key=>{const value=funds[key],stat=etf.etfStatistics(value),market=remote(key).market,analysis=etf.etfAnalysis(value,market,key),price=etf.etfMarketAnalysis(market,key),meta=etf.etfMeta(key,market);return {key,...meta,feeLabel:meta.fee==null?'待核验':meta.fee+'%',analysis:analysis.facts.join('\n')+'\n推断：'+analysis.inference,stance:analysis.stance,marketAsOf:price?dateTime(price.as_of):'未取得',warning:remote(key).warning||'',
        asOf:value?value.as_of:'持仓尚未取得',count:stat?stat.items:'--',top10:stat?numeric(stat.top10)+'%':'--',total:stat?numeric(stat.total)+'%':'--'};});
      extra.selectedFund=symbol;extra.selectedMeta=etf.etfMeta(symbol,remote(symbol).market);extra.selectedAsOf=fund?fund.as_of:'尚未取得';
      extra.overlaps=symbols.flatMap((first,i)=>symbols.slice(i+1).map(second=>{const value=etf.etfOverlap(funds[first],funds[second]);return {key:first+'-'+second,name:first+' / '+second,count:value?value.count:'--',weight:value?numeric(value.weight)+' 个百分点':'资料不足'};}));
      extra.compareRows=etf.etfCompareRows(funds,{symbols,filter:['shared','all','unique'][s.overlapType],search:s.query}).slice(0,30).map(row=>({...row,
        display:symbols.map(symbol=>({symbol,weight:Object.prototype.hasOwnProperty.call(row.weights,symbol)?numeric(row.weights[symbol])+'%':'--'}))}));
      rows=etf.etfFilteredHoldings(fund,{search:s.query,type:['all','stock','nonstock'][s.holdingType],sort:['weight-desc','weight-asc','name','source'][s.holdingSort]})
        .map((row,index)=>({...row,id:String(index),kind:'holding',brief:etf.etfTypes[row.type],subtitle:row.symbol+' · '+numeric(row.weight,4)+'%',name:row.name}));
    }
    if(s.tab==='earnings'){
      const day=require('../../services/earnings').easternDay(),limits=[7,30,90,Infinity],held=new Set(store.positions.filter(row=>row.market==='US').map(row=>row.symbol));
      const favorites=require('../../services/favorites').read(),watched=new Set(catalog().filter(row=>favorites.includes(row.key)).map(row=>row.symbol.replace(/^US:/,'')));
      rows=(ref.earnings.items||[]).filter(match).filter(row=>!s.scopeIndex||(s.scopeIndex===1?held:watched).has(row.symbol)).map(row=>{
        const until=row.earnings_date?Math.round((new Date(row.earnings_date)-new Date(day))/86400000):null;
        return {...row,until,kind:'earning',id:row.symbol,name:row.name||row.symbol,brief:row.industry||row.sector||'行业资料待核验',
          subtitle:row.symbol+' · '+(row.date_conflict?'来源冲突，待确认':until!==null&&until>=0?row.earnings_date+' · '+until+' 日后':'日期待更新')+' · '+(row.session||'时段未知')};
      }).filter(row=>s.daysIndex===3||row.until!==null&&row.until>=0&&row.until<limits[s.daysIndex]);
      rows.sort(s.sortIndex===1?(a,b)=>(b.dollar_volume||0)-(a.dollar_volume||0):s.sortIndex===2?(a,b)=>a.name.localeCompare(b.name):
        (a,b)=>(a.until!==null&&a.until>=0?a.until:1e6)-(b.until!==null&&b.until>=0?b.until:1e6));
      extra.referenceTime=dateTime(ref.earnings.collected_at);extra.coverage=ref.earnings.items.length;
      const symbol=s.financialSymbol||rows.find(row=>ref.fundamentals.some(item=>item.symbol===row.symbol))?.symbol||ref.fundamentals[0]?.symbol||rows[0]?.symbol||'';
      const report=ref.fundamentals.find(row=>row.symbol===symbol),schedule=ref.earnings.items.find(row=>row.symbol===symbol);
      const choices=ref.fundamentals.map(row=>({symbol:row.symbol,name:row.symbol+' · '+(row.company||'公司财报')}));
      if(symbol&&!report)choices.unshift({symbol,name:symbol+' · 未取得财报'});
      extra.financialSymbol=symbol;extra.financialSymbols=choices.map(row=>row.symbol);extra.financialNames=choices.map(row=>row.name);extra.financialIndex=Math.max(0,extra.financialSymbols.indexOf(symbol));
      extra.financial={symbol,name:report?.company||schedule?.name||symbol,available:!!report,hasSchedule:!!schedule,
        asOf:report?.data_as_of||'未取得',collectedAt:dateTime(report?.collected_at),
        scheduled:schedule?(schedule.date_conflict?'来源日期冲突，待确认':schedule.earnings_date?(schedule.earnings_date<day?'旧日期待更新 · ':'')+schedule.earnings_date:'日期待公布'):'暂无日程',
        note:report?(report.error||report.note||'年度申报，非季度/TTM；不能直接与季度 EPS 预期比较。'):symbol+' 尚无已取得的财报；不以其他公司数据或零值代替。',
        metrics:Object.values(report?.metrics||{}).map(metric=>({label:metric.label,value:numeric(metric.value)+' '+(metric.unit||''),period:(metric.start||'--')+' 至 '+(metric.end||'--')+' · 申报 '+(metric.filed||'--'),growth:metric.growth_pct==null?'同比基准未取得':'同比 '+numeric(metric.growth_pct)+'%'})),
        valuation:report?.valuation?'最近财年市盈率（非 TTM） '+numeric(report.valuation.annual_pe)+' · 价格 '+dateTime(report.valuation.price_as_of)+' · EPS报告期 '+(report.valuation.eps_as_of||'--')+'\n'+(report.valuation.error||report.valuation.note||''):''};
    }
    if(s.tab==='forecasts')rows=[...store.forecasts.slice().reverse().filter(match).map(row=>({...row,kind:'forecast',name:row.asset+' · '+row.horizon,brief:row.note||'手动冻结判断；不是自动模型预测',subtitle:LABELS[row.status]+' · '+dateTime(row.created_at)+' → '+dateTime(row.due_at)})),
      ...store.inputs.filter(row=>row.archive_kind==='forecast').filter(match).map(row=>({...row,kind:'input'}))];
    if(s.tab==='inputs')rows=[...store.inputs.map(row=>({...row,kind:'input'})),...store.cards.map(row=>({...row,id:row.id+'@'+row.version,kind:'version',name:row.name+' · v'+row.version,brief:row.facts,subtitle:dateTime(row.observed_at)})),
      ...nav.allNews().map(row=>({...row,kind:'news',name:row.title,brief:row.source,subtitle:dateTime(row.published_at)}))].filter(match).reverse();
    if(s.tab==='stats')rows=w.statistics().filter(row=>row.total).filter(match).map(row=>({...row,id:row.asset+':'+row.horizon+':'+row.cohort,kind:'stat',name:row.asset+' · '+row.horizon,
      subtitle:'方向样本 '+row.evaluated+' · 等待 '+row.pending+' · 缺失 '+row.missing+' · '+row.cohort,
      brief:'方向命中 '+(row.hit_rate===null?'--':numeric(row.hit_rate)+'%')+' · 平均纸上净收益 '+(row.net_return_pct===null?'--':numeric(row.net_return_pct)+'%')+
        '\nBrier '+numeric(row.brier,4)+' / 0.5 基线 '+numeric(row.baseline_brier,4)+' · 主观概率样本 '+row.probability_samples}));
    const total=rows.length,page=Math.min(s.page,Math.max(0,Math.ceil(total/s.pageSize)-1));
    this.setData({...extra,tabIndex:tabs.findIndex(row=>row.key===(s.tab==='landscape'?'cards':s.tab==='stats'?'inputs':s.tab)),rows:rows.slice(page*s.pageSize,(page+1)*s.pageSize).map(row=>({...row,earnings:require('../../services/earnings').label(row.target||row.key||(row.ticker?'US:'+row.ticker:['fundamental','earning'].includes(row.kind)?'US:'+row.symbol:''))})),total,page,pages:Math.max(1,Math.ceil(total/s.pageSize)),
      notice:s.tab==='earnings'?'美国东部日历，公开预计非公司确认；随包快照不会自动更新为新公告。':s.tab==='fundamentals'?'公开 SEC 年报参考快照，非季度/TTM；价格与估值另行核验。':
        s.tab==='forecasts'||s.tab==='stats'?'到期三分钟内没有同源有效报价记为缺失，不用次日价格回填；微信后台不持续采集。':s.tab==='etf'?'持仓日期不同，权重未归一化；现金、期货、负权重保留。缺失快照不按零持仓计算交集。':s.tab==='landscape'?'25 家公司与机构 · 官网核验 '+ref.landscape.reviewed_at+'；包括上市公司、非上市公司与非交易机构。':'个人研究仅保存在本设备；不自动同步或公开电脑研究。'});
  },
  open(event){const row=this.data.rows[Number(event.currentTarget.dataset.index)];if(!row)return;
    if(row.kind==='earning'){this.setData({financialSymbol:row.symbol});this.remember();this.render();if(wx.pageScrollTo)wx.pageScrollTo({selector:'#financial-detail',duration:0});return;}
    if(row.kind==='holding'){if(row.key)nav.detail('instrument',row.key);else wx.showModal({title:row.name,content:row.subtitle+'\n非股票项目，没有股票 K 线。',showCancel:false});return;}
    nav.detail(row.kind,row.id);},
  financialChange(event){const symbol=this.data.financialSymbols[Number(event.detail.value)];if(!symbol)return;this.setData({financialSymbol:symbol});this.remember();this.render();},
  openFinancial(){if(this.data.financial?.available)nav.detail('fundamental',this.data.financialSymbol);},
  openEarning(){if(this.data.financial?.hasSchedule)nav.detail('earning',this.data.financialSymbol);},
  newResearch(){nav.editor('card');},freeze(){nav.editor('forecast');},export(){wx.showModal({title:'导出手机个人研究？',content:'文件包含私人研究、持仓和本金；分享文件会把这些资料交给接收者。',success:result=>{if(result.confirm)files.exportFile('signal-research-backup.json',w.exportData());}});},
  importResearch(){files.choose(['json'],content=>{const result=files.parseDesktopResearch(content);wx.showModal({title:'导入桌面个人研究？',content:result.rows.length+' 个研究版本，仅保存到本手机，不上传。'+(result.truncated?'桌面文件已截断，只能导入文件内版本。':''),success:answer=>{
    if(!answer.confirm)return;try{const saved=w.importCards(result.rows);this.render();wx.showToast({title:'导入 '+saved.imported+'，已有 '+saved.skipped,icon:'none'});}catch(error){this.setData({error:error.message});}}});});},
  importArchive(){files.choose(['json'],content=>{const result=files.parseDesktopArchive(content);wx.showModal({title:'导入桌面研究账本？',content:result.rows.length+' 条原始/前向记录，仅本地只读保存。'+(result.truncated?'文件已截断，不能还原未导出的记录。':''),success:answer=>{
    if(!answer.confirm)return;try{const saved=w.importArchive(result.rows);this.render();wx.showToast({title:'导入 '+saved.imported+'，已有 '+saved.skipped,icon:'none'});}catch(error){this.setData({error:error.message});}}});});},
  importWorkbook(){files.choose(['xlsx'],buffer=>{const funds=files.parseWorkbook(buffer,this.data.importDate),names=Object.keys(funds);wx.showModal({title:'导入 ETF Excel？',
    content:names.map(symbol=>symbol+' · '+funds[symbol].holdings.length+' 条 · '+funds[symbol].as_of).join('\n')+'\n仅替换本手机的这些 ETF，未列出的快照保留。',success:answer=>{
      if(!answer.confirm)return;try{w.change(value=>{value.funds={...value.funds,...funds};});this.render();}catch(error){this.setData({error:error.message});}}});},true);},
  exportHoldings(){const fund=({...ref.funds,...w.read().funds})[this.data.fundSymbols[this.data.fundIndex]];
    if(!fund)return wx.showToast({title:'尚未取得该 ETF 持仓',icon:'none'});
    files.exportFile(fund.symbol+'-holdings-'+fund.as_of+'.csv','\uFEFF公司,代码,权重,类型,持仓日期\n'+fund.holdings.map(row=>[row.name,row.symbol,row.weight,row.type,fund.as_of].map(files.csvCell).join(',')).join('\n'));},
  importHoldings(){const symbol=this.data.fundSymbols[this.data.fundIndex],asOf=this.data.importDate;if(!asOf)return wx.showToast({title:'请先选择文件的持仓日期',icon:'none'});
    files.choose(['csv'],content=>{const fund=files.parseHoldings(content,symbol,asOf);wx.showModal({title:'导入 '+symbol+' 持仓？',content:fund.holdings.length+' 条项目，日期 '+asOf+'。只替换手机中的该基金快照。',success:result=>{
      if(!result.confirm)return;try{w.change(value=>{value.funds[symbol]=fund;});this.render();}catch(error){wx.showToast({title:error.message,icon:'none'});}}});});},
  onShareAppMessage(){return {title:'STock · 研究',path:'/pages/research/index'};}
});
function safeNetworkTab(tab){return tab==='cards'||tab==='inputs';}
