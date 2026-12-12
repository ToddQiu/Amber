const cloud=require('./cloud'), p=require('./present'), config=require('../config');
const encode=encodeURIComponent;
const field=(key,label,value='',type='text')=>({key,label,value:value===null?'':String(value),type});
const modal=options=>new Promise(resolve=>wx.showModal({...options,success:resolve,fail:()=>resolve({confirm:false})}));
const emptyPrivate=()=>({session:{},books:[],selected:null,portfolio:null,rows:[],recorded:[],pending:[],trades:[],summary:[],news:[],assets:[],indices:[],reports:[],report:null,form:null,whitelist:[],mood:null,cnn:null,query:'',ledger:false,synced:''});
function createPage(view) {return {
  data:{view,version:config.version,session:{},loading:false,error:'',synced:'',books:[],selected:null,portfolio:null,rows:[],recorded:[],pending:[],trades:[],summary:[],news:[],assets:[],indices:[],reports:[],report:null,form:null,saving:false,query:'',ledger:false,whitelist:[]},
  async onShow(){this.active=true;this.requestId=(this.requestId||0)+1;if(!cloud.read())return wx.reLaunch({url:'/pages/login/index'});
    // Clear account-specific view state before the first network response.
    if(this.seenEpoch!==cloud.currentEpoch()){this.allRows=[];this.setData(emptyPrivate());this.seenEpoch=cloud.currentEpoch();}
    await this.refresh();clearInterval(this.timer);if(this.active&&view!=='settings')this.timer=setInterval(()=>{if(!this.data.form&&!this.data.report)this.refresh();},config.refreshMs);},
  onHide(){this.active=false;this.requestId++;clearInterval(this.timer);this.setData({loading:false});},onUnload(){this.onHide();},
  async onPullDownRefresh(){try{await this.refresh();}finally{wx.stopPullDownRefresh();}},
  async refresh(){if(this.data.loading||!this.active)return;const id=++this.requestId;this.setData({loading:true,error:''});
    try{const session=await cloud.identify();if(!this.active||id!==this.requestId)return;
      if(this.seenEpoch!==cloud.currentEpoch()){this.allRows=[];this.setData(emptyPrivate());this.seenEpoch=cloud.currentEpoch();}
      this.setData({session});
      if(view==='portfolio'||view==='overview'){
        const result=await cloud.request('/api/portfolios');if(!this.active||id!==this.requestId)return;
        const books=p.directory(result),old=cloud.book(),selected=old&&books.find(b=>b.key===old.key);
        cloud.choose(selected||null);if(!selected){this.allRows=[];this.setData({portfolio:null,rows:[],recorded:[],pending:[],trades:[],summary:[]});}this.setData({books,selected:selected||null});
        if(view==='portfolio'&&selected)await this.readBook(selected,id);
      }
      if(view==='overview'){
        const [mood,news]=await Promise.all([cloud.request('/api/market-mood'),cloud.request('/api/news?cached=1')]);
        if(!this.active||id!==this.requestId)return;
        const cnn=(mood.daily_sentiment||{}).cnn||{};
        this.setData({mood:{score:p.number(mood.score,1),label:mood.label||'待计算',time:p.time(mood.as_of),tone:p.tone(typeof mood.score==='number'?mood.score-50:null)},cnn:{score:p.number(cnn.score,1),label:cnn.rating||'暂无数据',time:p.time(cnn.source_time)},news:p.news(news.news||news.items||[]).slice(0,30)});
      }
      if(view==='market'){
        const [assets,indices]=await Promise.all([cloud.request('/api/assets'),cloud.request('/api/indices')]);
        if(!this.active||id!==this.requestId)return;
        this.setData({assets:p.assetRows(assets),indices:(indices.quotes||[]).map(r=>({...r,value:p.number(r.price),change:p.pct(r.change_pct),time:p.time(r.quote_time),tone:p.tone(r.change_pct),statusText:({live:'实时',closed:'休市',break:'午休',delayed:'延迟行情',stale:'上次行情',waiting:'等待行情',unavailable:'行情缺失'})[r.status]||'参考行情'}))});
      }
      if(view==='research'){
        const [briefings,whitelist]=await Promise.all([cloud.request('/api/briefings'),cloud.request('/api/watchlist/whitelist')]);
        if(!this.active||id!==this.requestId)return;
        this.setData({reports:(briefings.reports||[]).map(r=>({...r,label:r.session_date+' · '+(r.kind==='morning'?'早报':'晚报')+' · 第'+r.revision+'版',time:p.time(r.completed_at||r.requested_at)})),whitelist:whitelist.items||[]});
      }
      if(this.active&&id===this.requestId)this.setData({synced:p.time(new Date().toISOString())});
    }catch(error){if(this.active&&id===this.requestId)this.fail(error);}
    finally{if(this.active&&id===this.requestId)this.setData({loading:false});}},
  fail(error){if(error.stale)return;this.setData({error:error.message});if(error.status===401)wx.reLaunch({url:'/pages/login/index'});},
  async readBook(book,id=this.requestId){const result=await cloud.request('/api/portfolio/snapshot?portfolio_id='+encode(book.id),{scope:book});
    if(!this.active||id!==this.requestId||cloud.book()?.key!==book.key)return;
    const portfolio=result.portfolio;
    this.allRows=(portfolio.positions||[]).map(r=>p.position(r,portfolio.base_currency));
    this.setData({portfolio,summary:p.summary(portfolio),rows:this.filtered(),pending:portfolio.pending_positions||[],trades:p.ledger(portfolio.trades||{}),
      recorded:(portfolio.recorded_assets||[]).map(r=>({...r,quantityText:p.number(r.quantity,0),valueText:p.number(r.market_value_base),costText:p.number(r.average_cost,4),time:r.as_of||'日期待补'}))});
    if(this.data.ledger)await this.readLedger(book,id);},
  async readLedger(book,id=this.requestId){const result=await cloud.request('/api/portfolio/details?portfolio_id='+encode(book.id),{scope:book});
    if(this.active&&id===this.requestId&&cloud.book()?.key===book.key)this.setData({trades:p.ledger(result.trades||{})});},
  filtered(){const q=this.data.query.toLowerCase();return(this.allRows||[]).filter(r=>(r.name+' '+r.symbol+' '+r.classification).toLowerCase().includes(q));},
  query(e){this.setData({query:e.detail.value});this.setData({rows:this.filtered()});},
  async openBook(e){const book=this.data.books.find(b=>b.key===e.currentTarget.dataset.key);if(!book)return;cloud.choose(book);
    if(view==='overview')return wx.switchTab({url:'/pages/portfolio/index'});
    ++this.requestId;this.setData({selected:book,portfolio:null,rows:[],recorded:[],pending:[],trades:[],summary:[],form:null,error:'',ledger:false,query:'',loading:false});await this.refresh();},
  backBooks(){++this.requestId;cloud.choose(null);this.setData({selected:null,portfolio:null,rows:[],form:null,loading:false});},
  async toggleLedger(){this.setData({ledger:!this.data.ledger});if(this.data.ledger)try{await this.readLedger(this.data.selected);}catch(error){this.fail(error);}},
  newBook(){this.setData({form:{kind:'book',title:'新建组合',fields:[field('name','组合名称')],scope:null},error:''});},
  renameBook(){this.setData({form:{kind:'book',title:'重命名组合',bookId:this.data.selected.id,fields:[field('name','组合名称',this.data.selected.name)],scope:this.data.selected},error:''});},
  trade(e){const row=this.allRows.find(r=>r.key===e.currentTarget.dataset.key),action=e.currentTarget.dataset.action;if(!row||!['buy','sell'].includes(action))return;
    this.setData({form:{kind:'trade',title:(action==='buy'?'加仓 · ':'减仓 · ')+row.name,row,action,scope:this.data.selected,
      requestId:'mini-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2),confirmed:false,fields:[field('quantity','成交数量','','digit'),field('execution_price','成交价格（'+row.currency+'）','','digit'),field('trade_date','实际成交日期（YYYY-MM-DD）'),field('fee','本次交易费用（'+row.currency+'；无费用填 0）','','digit'),...(action==='sell'?[field('extra_buy_fee','未计入均价的买入费用（'+row.currency+'）','0','digit')]:[]),field(action==='sell'?'sell_reason':'buy_reason','成交原因','','textarea')]},error:''});},
  addPosition(){this.setData({form:{kind:'opening',title:'登记实际建仓',scope:this.data.selected,requestId:'mini-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2),fields:[
    field('market','市场代码：CN / HK / US / KR / FUND','CN'),field('symbol','证券代码'),field('quantity','成交数量','','digit'),field('average_cost','成交单价（证券原币）','','digit'),field('trade_date','实际成交日期（YYYY-MM-DD）'),field('fee','本次交易费用（证券原币）','','digit'),field('buy_reason','买入原因','','textarea')]},error:''});},
  editAccount(){const a=this.data.portfolio.account||{};this.setData({form:{kind:'account',title:'组合本金与现金',scope:this.data.selected,principalCurrency:a.principal_currency||'CNY',fields:[field('principal','本金（'+(a.principal_currency||'CNY')+'；留空不修改）',a.principal,'digit'),...['CNY','HKD','USD','KRW'].map(c=>field('cash_'+c,'库存现金（'+c+'；留空不修改）',(a.cash_balances||{})[c],'digit'))]},error:''});},
  confirmCosts(e){this.setData({'form.confirmed':e.detail.value.includes('confirmed')});},
  input(e){const index=Number(e.currentTarget.dataset.index);if(!this.data.form?.fields[index])return;this.setData({['form.fields['+index+'].value']:e.detail.value});},
  cancel(){if(!this.data.saving)this.setData({form:null});},
  async save(){if(this.data.saving||!this.data.form)return;const form=this.data.form,input=Object.fromEntries(form.fields.map(f=>[f.key,f.value])),scope=form.scope;
    if(scope&&scope.key!==cloud.book()?.key)return this.fail(new Error('组合已切换，请重新打开表单'));
    const generation=cloud.currentEpoch();this.setData({saving:true,error:''});
    try{
      const confirm=await modal({title:'确认保存到云端？',content:'将更新'+(scope?.label||'当前工作台')+'。网页端、桌面端及有权限的成员会看到这次修改。'});if(!confirm.confirm)return;
      if(generation!==cloud.currentEpoch())throw new Error('登录状态已变化，请重新打开表单');
      if(form.kind==='book')await cloud.request('/api/portfolios',{method:'POST',data:{name:input.name,...(form.bookId?{id:form.bookId}:{})},scope});
      if(form.kind==='account'){
        const balances={...(this.data.portfolio.account.cash_balances||{})};let changed=false;
        for(const c of ['CNY','HKD','USD','KRW'])if(input['cash_'+c].trim()!==''){balances[c]=input['cash_'+c];changed=true;}
        await cloud.request('/api/portfolio/account',{method:'POST',data:{portfolio_id:scope.id,...(input.principal.trim()!==''?{principal:input.principal,principal_currency:form.principalCurrency}:{}),...(changed?{cash_balances:balances}: {})},scope});
      }
      if(form.kind==='trade')await cloud.request('/api/portfolio/adjust',{method:'POST',data:{...input,portfolio_id:scope.id,market:form.row.market,symbol:form.row.symbol,action:form.action,request_id:form.requestId,cost_fees_confirmed:form.confirmed},scope});
      if(form.kind==='opening')await cloud.request('/api/portfolio/positions',{method:'POST',scope,data:{market:input.market.trim().toUpperCase(),symbol:input.symbol.trim(),quantity:input.quantity,average_cost:input.average_cost,portfolio_id:scope.id,plan:{buy_reason:input.buy_reason},opening_trade:{trade_date:input.trade_date,fee:input.fee,request_id:form.requestId}}});
      if(form.kind==='password')await cloud.password(input.current,input.next);
      this.setData({form:null});wx.showToast({title:'已保存到云端',icon:'success'});await this.refresh();
    }catch(error){this.fail(error);}finally{this.setData({saving:false});}},
  changePassword(){this.setData({form:{kind:'password',title:'修改账号密码',fields:[field('current','当前密码','','password'),field('next','新密码（至少 12 个字符）','','password')]},error:''});},
  async logout(){const result=await modal({title:'退出 STock？',content:'不会删除云端资料或之前的手机本地记录。'});if(!result.confirm)return;
    try{await cloud.logout();}catch(error){wx.showToast({title:'已退出本机，云端会话未能撤销',icon:'none'});}wx.reLaunch({url:'/pages/login/index'});},
  async openReport(e){const id=e.currentTarget.dataset.id;try{const record=await cloud.request('/api/briefings/report?id='+encode(id));const r=record.report||{};
      this.setData({report:{...record,title:r.title||'早晚报',summary:r.summary||record.error||'本期内容尚未完成',time:p.time(r.generated_at),sentiment:(r.sentiment_snapshot||{}).rows||[],sources:r.sources||[]},error:''});}catch(error){this.fail(error);}},
  closeReport(){this.setData({report:null});},
  async pdf(){if(!this.data.report)return;try{await cloud.downloadReport(this.data.report.id);}catch(error){this.fail(error);}},
  async exportPdf(){if(!this.data.report)return;try{const result=await cloud.request('/api/briefings/export',{method:'POST',data:{id:this.data.report.id}});wx.showToast({title:'已提交生成，请稍后重新打开',icon:'none'});}catch(error){this.fail(error);}},
  copySource(e){const url=e.currentTarget.dataset.url;if(/^https?:\/\/[^\s]+$/.test(url||''))wx.setClipboardData({data:url});},
  legacyBackup(){wx.showModal({title:'导出旧版手机记录',content:'仅导出本设备旧版记录，不会写入云端。文件可能包含私人持仓，请妥善保管。',success:result=>{if(!result.confirm)return;
    try{const keys=wx.getStorageInfoSync().keys.filter(k=>/^(signal\.|stock\.(portfolio|investment)\.)/.test(k)),data=Object.fromEntries(keys.map(k=>[k,wx.getStorageSync(k)]));
      const filePath=wx.env.USER_DATA_PATH+'/STock-local-backup-'+Date.now()+'.json';wx.getFileSystemManager().writeFileSync(filePath,JSON.stringify({format:'stock-legacy-phone-backup',data}),'utf8');
      if(wx.shareFileMessage)wx.shareFileMessage({filePath,fileName:'STock-旧版手机记录.json'});else wx.showToast({title:'已保存到小程序文件目录',icon:'none'});
    }catch(error){this.fail(error);}}});}
};}
module.exports={createPage};
