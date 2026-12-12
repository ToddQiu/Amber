const nav=require('../../services/navigation');
const api=require('../../services/api');
const w=require('../../services/workspace');
const quotes=require('../../services/quotes');
const favorites=require('../../services/favorites');
const {catalog,numeric,dateTime}=require('../../services/presentation');
const newsEngine=require('../../services/news');
const TABS=[['movements','异动'],['sentiment','新闻情绪'],['social','社交与政策'],['korea','三星 / 海力士'],['feed','新闻流'],['alerts','告警'],['watchlist','股票池'],['funds','中国基金']].map(([key,label])=>({key,label}));
const EVENT_KEYS=['feed','movements','alerts','sentiment','social'];
const SECTIONS=[{key:'events',label:'事件中心'},...TABS.filter(row=>!EVENT_KEYS.includes(row.key))];
Page({
  data:{tabs:TABS,sections:SECTIONS,eventTabs:EVENT_KEYS.map(key=>TABS.find(row=>row.key===key)),sectionIndex:0,inEvents:true,title:'事件中心',tab:'feed',tabIndex:4,query:'',rows:[],error:'',loading:false,fundSearched:false,adrPrice:'',ratio:'',usdkrw:'',premium:'--',gold:'0.5',btc:'1',enabled:false,
    sortIndex:0,sorts:['报道数从多到少','偏多数从多到少','偏空数从多到少','最近事件','名称']},
  onLoad(options){this.queries={};const saved=wx.getStorageSync('signal.monitor.preferences')||{};
    for(const row of TABS)if(saved.queries&&typeof saved.queries[row.key]==='string')this.queries[row.key]=saved.queries[row.key].slice(0,100);
    const tab=TABS.some(row=>row.key===options.tab)?options.tab:TABS.some(row=>row.key===saved.tab)?saved.tab:'feed';
    this.lastEventTab=EVENT_KEYS.includes(saved.eventTab)?saved.eventTab:'feed';
    const values={tab,query:this.queries[tab]||'',sortIndex:Number.isInteger(saved.sortIndex)&&saved.sortIndex>=0&&saved.sortIndex<5?saved.sortIndex:0};for(const key of ['adrPrice','ratio','usdkrw'])if(typeof saved[key]==='string'&&saved[key].length<=40&&(!saved[key]||Number.isFinite(Number(saved[key]))&&Number(saved[key])>0))values[key]=saved[key];this.setData(values);this.syncSection();},
  syncSection(){const inEvents=EVENT_KEYS.includes(this.data.tab);if(inEvents)this.lastEventTab=this.data.tab;
    this.setData({inEvents,sectionIndex:SECTIONS.findIndex(row=>row.key===(inEvents?'events':this.data.tab)),title:inEvents?'事件中心':'市场监测'});},
  chooseSection(event){const section=SECTIONS[Number(event.detail.value)];if(section)this.tabChange({currentTarget:{dataset:{key:section.key==='events'?this.lastEventTab:section.key}}});},
  remember(){this.queries[this.data.tab]=this.data.query;try{wx.setStorageSync('signal.monitor.preferences',{tab:this.data.tab,eventTab:this.lastEventTab,queries:this.queries,adrPrice:this.data.adrPrice,ratio:this.data.ratio,usdkrw:this.data.usdkrw,sortIndex:this.data.sortIndex});}catch(_){this.setData({error:'筛选记忆保存失败，个人研究未改变'});}},
  onShow(){this.visible=true;this.setData({loading:false});try{this.render();this.schedule();if(['feed','sentiment','alerts','korea','movements'].includes(this.data.tab))this.refresh();}catch(error){this.setData({error:error.message});}},
  onHide(){this.visible=false;this.requestId=(this.requestId||0)+1;clearInterval(this.timer);},onUnload(){this.onHide();},
  schedule(){clearInterval(this.timer);if(this.visible&&['feed','sentiment','alerts','korea'].includes(this.data.tab))this.timer=setInterval(()=>{
    if(this.data.tab==='korea'){const now=new Date(Date.now()+9*3600000),minute=now.getUTCHours()*60+now.getUTCMinutes();
      if(now.getUTCDay()===0||now.getUTCDay()===6||minute<540||minute>=930)return;}
    this.refresh();},60000);},
  chooseTab(event){const tab=TABS[Number(event.detail.value)];if(tab)this.tabChange({currentTarget:{dataset:{key:tab.key}}});},
  tabChange(event){const tab=event.currentTarget.dataset.key;if(!TABS.some(row=>row.key===tab))return;
    this.requestId=(this.requestId||0)+1;this.remember();this.setData({tab,query:this.queries[tab]||'',error:'',loading:false});this.syncSection();this.remember();this.render();this.schedule();
    if(['feed','sentiment','alerts','korea','movements'].includes(tab))this.refresh();},
  queryChange(event){const query=event.detail.value.slice(0,100);if(this.data.tab==='funds'){this.requestId=(this.requestId||0)+1;this.setData({loading:false,error:''});}
    this.setData({query});this.remember();this.render();},
  sortChange(event){const index=Number(event.detail.value);if(!Number.isInteger(index)||index<0||index>=this.data.sorts.length)return;this.setData({sortIndex:index});this.remember();this.render();},
  render(){let rows=[],store=w.read(),query=this.data.query.toLowerCase();
    if(this.data.tab==='funds')rows=this.fundResults&&this.fundResults.query===this.data.query?this.fundResults.rows:[];
    if(this.data.tab==='feed')rows=nav.allNews().map(row=>({...row,kind:'news',name:row.title,brief:(row.business||'财经事件')+'\n'+row.impact_reason,meta:dateTime(row.published_at)+' · '+row.source}));
    if(this.data.tab==='sentiment'){
      rows=newsEngine.sentiment(api.news()).sort([ (a,b)=>b.count-a.count,(a,b)=>b.bullish-a.bullish,(a,b)=>b.bearish-a.bearish,
        (a,b)=>b.latest.localeCompare(a.latest),(a,b)=>a.name.localeCompare(b.name,'zh-CN')][this.data.sortIndex]).map(row=>({...row,kind:'sentiment',brief:row.business,
        meta:row.count+' 条 · 偏多 '+row.bullish+' / 偏空 '+row.bearish+' / 混合 '+row.neutral+' / 待核验 '+row.unknown+'\n'+dateTime(row.latest)}));
    }
    if(this.data.tab==='social')rows=store.social.slice().reverse().map(row=>({...row,kind:'social',name:row.platform+' · '+(row.symbol||'市场'),brief:row.excerpt,meta:w.STANCES[row.stance]+' · '+(row.as_of||'原文日期未填')}));
    if(this.data.tab==='alerts')rows=store.alerts.slice().reverse().map(row=>({...row,kind:'alert',name:row.asset+' '+numeric(row.change)+'%',brief:row.reason,meta:dateTime(row.time)+' · '+row.source}));
    if(this.data.tab==='korea')rows=[['005930.KS','三星电子','半导体、智能手机、显示及消费电子。'],['000660.KS','SK 海力士','DRAM、NAND 与 HBM 存储芯片。']].map(([symbol,name,brief])=>{
      const quote=quotes.readQuotes().find(row=>row.symbol===symbol&&row.market==='KR');return {id:'KR:'+symbol,kind:'instrument',name,brief,
        meta:symbol+' · '+(quote?numeric(quote.price)+' KRW · '+dateTime(quote.price_time)+' · '+quote.quote_status:'未取得参考行情')};});
    if(this.data.tab==='watchlist')rows=catalog().map(row=>({...row,id:row.company?row.key.slice(8):row.key,kind:row.company?'company':'instrument',meta:row.symbol,favorite:favorites.read().includes(row.key)}));
    if(this.data.tab==='movements'){
      const ids=new Set(store.positions.map(row=>row.market+':'+row.symbol));ids.add('KR:005930.KS');ids.add('KR:000660.KS');
      rows=quotes.readQuotes().filter(row=>ids.has(row.market+':'+row.symbol)&&typeof row.change_pct==='number').sort((a,b)=>Math.abs(b.change_pct)-Math.abs(a.change_pct)).map(row=>{
        const key=row.market+':'+row.symbol,position=store.positions.find(item=>item.market+':'+item.symbol===key)||{},company=catalog().find(item=>item.key===key)||{};
        return {id:key,kind:'instrument',name:position.name||company.name||row.name||row.symbol,brief:(position.business||company.brief||'主营资料待补充')+'\n较来源前收 '+numeric(row.change_pct)+'% · 公开参考，非秒级涨速',meta:row.symbol+' · '+dateTime(row.price_time)+' · 原因尚未确认'};});
    }
    this.setData({tabIndex:TABS.findIndex(row=>row.key===this.data.tab),fundSearched:!!this.fundResults&&this.fundResults.query===this.data.query,
      rows:rows.filter(row=>this.data.tab==='funds'||JSON.stringify(row).toLowerCase().includes(query)).slice(0,100).map(row=>({...row,custom:store.watchlist.some(item=>item.key===row.key)})),
      ...(!this.alertDirty?{enabled:store.alertSettings.enabled,gold:String(store.alertSettings.gold),btc:String(store.alertSettings.btc)}:{})});
  },
  open(event){const row=this.data.rows[Number(event.currentTarget.dataset.index)];if(!row)return;
    if(row.kind==='social'){wx.showModal({title:row.name,content:row.brief+'\n'+row.meta,confirmText:'复制原文',success:result=>{if(result.confirm)wx.setClipboardData({data:row.url});}});return;}
    if(row.kind==='alert'){nav.detail('asset',row.asset);return;}nav.detail(row.kind,row.id);},
  favorite(event){try{favorites.toggle(event.currentTarget.dataset.key);this.render();}catch(error){this.setData({error:error.message});}},
  addWatch(){nav.editor('watch');},
  editWatch(event){nav.editor('watch',event.currentTarget.dataset.key);},
  removeWatch(event){const key=event.currentTarget.dataset.key;wx.showModal({title:'删除自建股票池标的？',content:'只删除 '+key+' 的目录与关注，不删除持仓或研究记录。',success:result=>{
    if(result.confirm)try{w.removeWatch(key);this.render();}catch(error){this.setData({error:error.message});}}});},
  record(){nav.editor('social');},
  inbox(){nav.editor('inbox');},
  input(event){const key=event.currentTarget.dataset.key;if(!['adrPrice','ratio','usdkrw','gold','btc'].includes(key))return;if(['gold','btc'].includes(key))this.alertDirty=true;this.setData({[key]:event.detail.value});this.remember();},
  toggle(event){this.setData({enabled:event.detail.value});this.saveAlerts();},
  saveAlerts(){try{const gold=w.number(this.data.gold,'黄金阈值'),btc=w.number(this.data.btc,'BTC 阈值');if(gold<=0||btc<=0)throw new Error('异动阈值须大于零');
    w.change(value=>{value.alertSettings={enabled:this.data.enabled,gold,btc};});this.alertDirty=false;this.setData({error:''});wx.showToast({title:'提醒设置已保存',icon:'none'});}catch(error){this.alertDirty=true;this.setData({error:error.message});wx.showToast({title:error.message,icon:'none'});}},
  premium(){try{const local=quotes.readQuotes().find(row=>row.market==='KR'&&row.symbol==='000660.KS');const adr=w.number(this.data.adrPrice,'ADR 美元价'),ratio=w.number(this.data.ratio,'每份 ADR 对应普通股数'),fx=w.number(this.data.usdkrw,'每美元韩元数');
    if(!local||!(adr>0&&ratio>0&&fx>0))throw new Error('需要海力士参考价、ADR 价格、已核验换股比例与汇率');
    this.setData({premium:numeric((adr/(local.price/fx*ratio)-1)*100),error:''});}catch(error){this.setData({error:error.message});}},
  onPullDownRefresh(){return this.refresh().finally(()=>wx.stopPullDownRefresh());},
  async refresh(){if(this.data.loading)return;const requestId=this.requestId=(this.requestId||0)+1;this.setData({loading:true,error:''});
    try{
      if(this.data.tab==='funds'){const query=this.data.query,rows=await quotes.searchFunds(query);if(this.visible&&requestId===this.requestId){this.fundResults={query,rows:rows.map(row=>({...row,id:row.key,kind:'instrument',meta:row.symbol}))};this.render();}return;}
      if(['korea','movements'].includes(this.data.tab)){
        const targets=this.data.tab==='korea'?['KR:005930.KS','KR:000660.KS']:[...new Set([...w.read().positions.filter(row=>row.market!=='ASSET').map(row=>row.market+':'+row.symbol),'KR:005930.KS','KR:000660.KS'])];
        const failures=[];for(const target of targets){if(!this.visible||requestId!==this.requestId)break;try{await quotes.refresh(target);}catch(error){failures.push(target+'：'+error.message);}}
        if(failures.length)throw new Error(failures.join('；'));
      }else if(this.data.tab==='alerts'){const result=await api.snapshot('market');w.advance(result.data.assets);require('../../services/alerts').observe(result.data.assets);}
      else if(['feed','sentiment'].includes(this.data.tab))await api.snapshot('overview');
      else wx.showToast({title:'本地记录已重新读取；此页无网络采集',icon:'none'});
      if(this.visible&&requestId===this.requestId)this.render();
    }catch(error){if(this.visible&&requestId===this.requestId){this.render();this.setData({error:error.message});}}
    finally{if(this.visible&&requestId===this.requestId)this.setData({loading:false});}
  },
  useFund(event){const row=this.data.rows[Number(event.currentTarget.dataset.index)];if(!row)return;const token=w.id('draft');
    try{wx.setStorageSync('signal.draft.'+token,{name:row.name,symbol:row.symbol,market:'FUND',currency:'CNY',business:row.brief});nav.go('/pages/editor/index?kind=position&seed='+token);}
    catch(error){wx.showToast({title:'未能建立持仓草稿，请检查本机存储',icon:'none'});}},
  onShareAppMessage(){return {title:'STock · '+this.data.title,path:'/pages/monitor/index?tab='+this.data.tab};}
});
