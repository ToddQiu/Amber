const w=require('../../services/workspace');
const api=require('../../services/api');
const quotes=require('../../services/quotes');
const nav=require('../../services/navigation');
const favorites=require('../../services/favorites');
const books=require('../../services/portfolio_books');
const {numeric,catalog}=require('../../services/presentation');
Page({
  data:{bookDetail:false,books:[],bookName:'',bookEditing:false,bookDraft:'',rows:[],favorites:[],query:'',sortIndex:0,sorts:['名称','市值（显示币种）','今日盈亏（显示币种）','总盈亏（显示币种）'],error:'',loading:false,total:'--',principal:'--',loss:'--'},
  onLoad(){const saved=wx.getStorageSync('signal.portfolio.preferences')||{};this.setData({query:typeof saved.query==='string'?saved.query.slice(0,100):'',sortIndex:Number.isInteger(saved.sortIndex)&&saved.sortIndex>=0&&saved.sortIndex<4?saved.sortIndex:0});},
  remember(){try{wx.setStorageSync('signal.portfolio.preferences',{query:this.data.query,sortIndex:this.data.sortIndex});}catch(_){this.setData({error:'筛选记忆保存失败，仓位记录未改变'});}},
  onShow(){this.visible=true;this.setData({loading:false});try{this.render();if(!this.lastRefresh||Date.now()-this.lastRefresh>60000)this.refresh();}catch(error){this.setData({error:error.message});}},
  onHide(){this.visible=false;this.requestId=(this.requestId||0)+1;},onUnload(){this.onHide();},
  render(){const assetQuotes=((((api.cached('market')||{}).data)||{}).assets)||[],result=w.portfolio([...quotes.readQuotes(),...assetQuotes]);
    const directory=books.list().map(book=>{const value=w.portfolio([...quotes.readQuotes(),...assetQuotes],book.id);return {...book,count:value.rows.length,total:numeric(value.total),currency:value.account.base_currency,complete:value.complete};});
    this.setData({books:directory,bookName:directory.find(b=>b.id===books.selected()).name});
    let rows=result.rows.filter(row=>JSON.stringify(row).toLowerCase().includes(this.data.query.toLowerCase()));
    const key=['name','market_value_base','daily_pnl_base','pnl_base'][this.data.sortIndex];
    if(key==='name')rows.sort((a,b)=>a.name.localeCompare(b.name,'zh-CN'));
    else rows.sort((a,b)=>{const first=a[key],second=b[key];
      return first===null?second===null?a.name.localeCompare(b.name):1:second===null?-1:second-first;});
    const watch=favorites.read();this.setData({rows:rows.map(row=>({...row,priceText:numeric(row.price),valueText:numeric(row.market_value),pnlText:numeric(row.pnl),dailyText:numeric(row.daily_pnl),pctText:numeric(row.pnl_pct),earnings:require('../../services/earnings').label(row.market+':'+row.symbol),
      brief:row.business||((catalog().find(item=>item.key===row.market+':'+row.symbol||item.symbol===row.symbol)||{}).brief)||'主营资料待补充'})),
      favorites:catalog().filter(row=>watch.includes(row.key)&&JSON.stringify(row).toLowerCase().includes(this.data.query.toLowerCase())),
      total:numeric(result.total),principal:numeric(result.account.principal_base),loss:numeric(result.loss_pct),cash:numeric(result.account.cash_base),baseCurrency:result.account.base_currency,
      complete:result.complete,count:result.rows.length,known:numeric(result.known_total)});},
  openBook(event){try{this.requestId=(this.requestId||0)+1;books.select(event.currentTarget.dataset.id);this.setData({bookDetail:true,loading:false,query:'',error:''});this.render();this.refresh();}catch(error){this.setData({error:error.message});}},
  backBooks(){this.setData({bookDetail:false,bookEditing:false});this.render();},
  newBook(){this.editingBook=null;this.setData({bookEditing:true,bookDraft:'',error:''});},
  renameBook(event){this.editingBook=event.currentTarget.dataset.id||books.selected();this.setData({bookEditing:true,bookDraft:books.list().find(b=>b.id===this.editingBook).name,error:''});},
  bookInput(event){this.setData({bookDraft:event.detail.value});},
  cancelBook(){this.setData({bookEditing:false});},
  saveBook(){try{const result=books.save(this.data.bookDraft,this.editingBook);this.setData({bookEditing:false});if(!this.editingBook){this.requestId=(this.requestId||0)+1;books.select(result.id);this.setData({bookDetail:true,loading:false});}this.render();}catch(error){this.setData({error:error.message});}},
  deleteBook(event){const id=event.currentTarget.dataset.id;wx.showModal({title:'删除空组合？',content:'有持仓、资金或研究记录的组合不会被删除。',success:result=>{if(result.confirm)try{books.remove(id);this.render();}catch(error){this.setData({error:error.message});}}});},
  queryChange(event){this.setData({query:event.detail.value.slice(0,100)});this.remember();this.render();},
  sortChange(event){const index=Number(event.detail.value);if(!Number.isInteger(index)||index<0||index>=4)return;this.setData({sortIndex:index});this.remember();this.render();},
  add(){nav.editor('position');},account(){nav.editor('account');},
  analysis(){nav.go('/pages/portfolio-research/index');},
  investment(event){nav.go('/pages/investment/index?tab='+event.currentTarget.dataset.tab);},
  edit(event){nav.editor('position',event.currentTarget.dataset.id);},
  open(event){nav.detail('position',event.currentTarget.dataset.id);},
  instrument(event){const key=event.currentTarget.dataset.key;nav.detail(key.startsWith('COMPANY:')?'company':'instrument',key.startsWith('COMPANY:')?key.slice(8):key);},
  browse(){nav.go('/pages/monitor/index?tab=watchlist');},
  remove(event){const identifier=event.currentTarget.dataset.id;wx.showModal({title:'删除这笔持仓？',content:'只删除手机记录，不改变电脑持仓或券商账户。',confirmColor:'#b9384c',success:result=>{
    if(!result.confirm)return;try{w.removePosition(identifier);this.render();}catch(error){this.setData({error:error.message});}}});},
  clear(){wx.showModal({title:'清空当前组合？',content:'只清空 '+this.data.bookName+' 的持仓、本金和现金。其他组合及研究记录保留。此操作不可撤销。',confirmColor:'#b9384c',confirmText:'清空',success:result=>{
    if(!result.confirm)return;try{w.clearPositions();this.render();}catch(error){this.setData({error:error.message});}}});},
  favorite(event){try{favorites.toggle(event.currentTarget.dataset.key);this.render();}catch(error){this.setData({error:error.message});}},
  onPullDownRefresh(){return this.refresh().finally(()=>wx.stopPullDownRefresh());},
  async refresh(){if(this.data.loading)return;const requestId=this.requestId=(this.requestId||0)+1;this.setData({loading:true,error:''});const errors=[];
    try{const all=this.data.bookDetail?w.read().positions:books.list().flatMap(b=>w.read(b.id).positions),positions=[...new Map(all.map(r=>[r.market+':'+r.symbol,r])).values()],queue=positions.slice();let done=0;this.lastRefresh=Date.now();
      require('../../services/securities').refreshProfiles(positions).then(()=>{if(this.visible&&requestId===this.requestId)this.render();}).catch(error=>{if(this.visible&&requestId===this.requestId)this.setData({error:'行业资料更新失败：'+error.message});});
      const worker=async()=>{while(queue.length&&this.visible&&requestId===this.requestId){const row=queue.shift();
        try{if(row.market==='ASSET'){await api.snapshot('market');continue;}
          await quotes.refresh(row.market+':'+row.symbol);
        }catch(error){errors.push(row.symbol+'：'+error.message);}
        done++;if(this.visible&&requestId===this.requestId){this.render();this.setData({progress:'已处理 '+done+' / '+positions.length,error:errors.join('；')});}
      }};
      await Promise.all([worker(),worker(),worker()]);
      if(this.visible&&requestId===this.requestId)try{this.setData({progress:'正在核对汇率'});await quotes.refreshRates();}catch(error){errors.push('汇率未更新，保留原换算率：'+error.message);}
      if(this.visible&&requestId===this.requestId){this.render();this.setData({error:errors.join('；')});}
    }catch(error){if(this.visible&&requestId===this.requestId)this.setData({error:error.message});}finally{if(this.visible&&requestId===this.requestId)this.setData({loading:false,progress:'本轮刷新结束；失败项保留上次报价及时间'});}},
  onShareAppMessage(){return {title:'STock · 市场研究',path:'/pages/overview/index'};}
});
