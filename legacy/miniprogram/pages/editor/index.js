const w=require('../../services/workspace');
const api=require('../../services/api');
const nav=require('../../services/navigation');
const {defaultCurrency}=require('../../services/identifiers');
const STANCES=Object.keys(w.STANCES);
function field(key,label,value='',type='text',options=[]){return {key,label,value:value===null?'':value,type,options,index:Math.max(0,options.findIndex(row=>row.value===value))};}
const choices=(values,labels=values)=>values.map((value,index)=>({value,label:labels[index]}));
Page({
  data:{title:'编辑',fields:[],evidence:[],error:'',saving:false,keyboardHeight:0,groupIndex:0,groups:[],activeGroup:'base',roles:['证据','反证','待核验线索']},
  onLoad(options){
    this.active=true;this.saveRequest=0;
    this.portfolioId=require('../../services/portfolio_books').selected();
    this.kind=nav.parameter(options.kind);this.identifier=nav.parameter(options.id);this.draftKey=require('../../services/portfolio_books').key('signal.edit.'+this.kind+'.'+this.identifier,this.portfolioId);
    try{
      let initial={};
      if(options.seed){initial=wx.getStorageSync('signal.draft.'+options.seed)||{};wx.removeStorageSync('signal.draft.'+options.seed);}
      else if(this.kind==='card'&&this.identifier)initial=w.cards().find(row=>row.id===this.identifier)||{};
      else if(this.kind==='position'&&this.identifier)initial=w.read().positions.find(row=>row.id===this.identifier)||{};
      else if(this.kind==='account')initial={...w.read().account,...w.read().account.rates};
      else if(this.kind==='watch'&&this.identifier)initial=w.read().watchlist.find(row=>row.key===this.identifier)||{};
      const saved=options.seed?null:wx.getStorageSync(this.draftKey);
      if(saved&&saved.kind===this.kind)initial=saved.value;
      this.base=initial;let fields=[],title='';
      if(this.kind==='card'){
        title=this.identifier?'编辑研究 / 复盘':'新建研究';
        fields=[field('name','公司 / 标的',initial.name),field('target','市场:代码 / 公司标识',initial.target),
          field('kind','研究类型',initial.kind||'stock','select',choices(['stock','cvc','asset'],['个人股票研究','CVC 公司研究','资产专题'])),
          field('stance','当前判断',initial.stance==='unknown'?'neutral':initial.stance||'neutral','select',choices(STANCES,Object.values(w.STANCES))),
          field('data_as_of','资料截至',initial.data_as_of,'date'),field('horizon','研究期限',initial.horizon)];
        for(const [key,label]of Object.entries(w.FIELDS))fields.push(field(key,label,initial[key],'textarea'));
        for(const [stance,label]of Object.entries(w.STANCES))for(const [key,title]of Object.entries({thesis:'情景推断',conditions:'成立条件',invalidation:'失效条件'}))
          fields.push(field(stance+'_'+key,label+' · '+title,(initial.scenarios||{})[stance]&&initial.scenarios[stance][key],'textarea'));
      }else if(this.kind==='position'){
        title=this.identifier?'调整持仓':'添加持仓';fields=[field('name','证券正式名称',initial.name,'readonly'),
          field('market','市场',initial.market||'US','select',choices(['US','HK','CN','KR','FUND','ASSET'],['美股','港股','A 股','韩股','中国基金','资产专题'])),
          field('symbol','代码',initial.symbol),field('business','主营 / 产品简介',initial.business,'textarea'),
          field('currency','报价币种',initial.currency||defaultCurrency(initial.market||'US'),'readonly'),field('quantity','数量 / 份额',initial.quantity,'number'),
          field('cost','原始平均成本（每股 / 每份）',initial.original_cost??initial.cost,'number'),field('manual_price','手动参考价（可留空）',initial.manual_price,'number'),field('price_date','手动参考价日期',initial.price_date,'date')];
        fields.push(field('cost_currency','本次输入的成本币种',initial.cost_currency||initial.currency||defaultCurrency(initial.market||'US'),'select',choices(['USD','CNY','HKD','KRW'])),field('cost_fx_rate','1 成本原币折合报价币（异币必填）',initial.cost_fx_rate||'','number'),field('cost_fx_date','换算率日期（异币必填）',initial.cost_fx_date||'','date'));
      }else if(this.kind==='account'){
        title='账户与风险规则';fields=[field('owner','负责人',initial.owner||''),field('strategy','策略分类',initial.strategy||''),field('benchmark','比较基准（市场:代码）',initial.benchmark||''),field('base_currency','显示基准币种',initial.base_currency||'CNY','select',choices(['CNY','USD','HKD','KRW'])),field('principal','累计净投入本金（原币）',initial.principal,'number'),field('principal_currency','本金原币',initial.principal_currency||'CNY','select',choices(['CNY','USD','HKD','KRW'])),field('cash','未投资现金（原币）',initial.cash||0,'number'),field('cash_currency','现金原币',initial.cash_currency||'CNY','select',choices(['CNY','USD','HKD','KRW'])),field('position_limit','单一持仓上限 %',initial.position_limit||35,'number'),field('top5_limit','前五大持仓上限 %',initial.top5_limit||80,'number'),field('sector_limit','行业上限 %',initial.sector_limit||50,'number'),
          ...['USD','HKD','KRW'].map(currency=>field(currency,'1 '+currency+' 换算人民币（可留空）',initial[currency],'number'))];
      }else if(this.kind==='forecast'){
        title='冻结前向判断';fields=[field('asset','标的',initial.asset||'GOLD','select',choices(['GOLD','BTC'],['黄金','Bitcoin'])),
          field('horizon','周期',initial.horizon||'1h','select',choices(['15m','1h','24h'],['15 分钟','1 小时','24 小时'])),
          field('stance','方向判断',initial.stance||'neutral','select',choices(STANCES,Object.values(w.STANCES))),field('note','判断依据',initial.note,'textarea'),
          field('up_probability','研究者主观上涨概率 0–1（可留空；未校准）',initial.up_probability,'number'),
          field('fee_bps','单边费用（基点）',initial.fee_bps||0,'number'),field('slippage_bps','单边滑点（基点）',initial.slippage_bps||0,'number')];
      }else if(this.kind==='watch'){
        title=this.identifier?'编辑股票池':'添加股票池标的';fields=[field('key','市场:代码',initial.key),field('name','中文名称',initial.name),
          field('brief','主营 / 产品简介',initial.brief,'textarea'),field('url','资料来源（可留空）',initial.url),field('reviewedAt','资料日期',initial.reviewedAt,'date')];
      }else if(this.kind==='inbox'){
        title='添加新闻原文';fields=[field('title','原文标题',initial.title,'textarea'),field('summary','原文摘录',initial.summary,'textarea'),
          field('source','来源媒体',initial.source),field('url','原文链接',initial.url),field('target','市场:代码（可留空）',initial.target),
          field('business','公司 / 事件简介',initial.business,'textarea'),field('published_at','原文发布时间（含时区；未知可留空）',initial.published_at)];
      }else if(this.kind==='social'){
        title='记录社交表态';fields=[field('platform','平台',initial.platform||'X','select',choices(['X','Threads','小红书','抖音','Trump'])),field('symbol','代码（可留空）',initial.symbol),
          field('stance','明确表态',initial.stance||'bullish','select',choices(['bullish','bearish'],['看多','看空'])),field('excerpt','原文摘录',initial.excerpt,'textarea'),field('url','原文链接',initial.url),field('as_of','原文日期',initial.as_of,'date')];
      }else throw new Error('编辑类型不支持，请返回原页面');
      this.values=Object.fromEntries(fields.map(row=>[row.key,row.value]));
      const groups=this.kind==='card'?[['base','基础信息'],['business','公司与事实'],['valuation','估值与宏观'],['scenarios','看多 / 中性 / 看空'],['review','风险与复盘'],['evidence','证据与反证']]:this.kind==='position'?[['base','标的信息'],['position','数量与成本']]:[['base',title]];
      fields=fields.map(row=>({...row,group:this.kind==='card'?(['business','facts','fundamentals','strategic_fit'].includes(row.key)?'business':['valuation','macro','expected_baseline'].includes(row.key)?'valuation':['risks','review'].includes(row.key)?'review':/^(bullish|neutral|bearish)_/.test(row.key)?'scenarios':'base'):this.kind==='position'&&['currency','quantity','cost','cost_currency','cost_fx_rate','cost_fx_date','manual_price','price_date'].includes(row.key)?'position':'base'}));
      this.setData({title,fields,groups:groups.map(([key,label])=>({key,label})),evidence:(initial.evidence||[]).map(row=>({...row,roleIndex:Math.max(0,['support','counter','lead'].indexOf(row.role))}))});
      wx.setNavigationBarTitle({title});
      this.keyboardListener=event=>this.setData({keyboardHeight:Math.max(0,event.height||0)});
      if(wx.onKeyboardHeightChange)wx.onKeyboardHeightChange(this.keyboardListener);
    }catch(error){this.setData({error:error.message});}
  },
  input(event){const key=event.currentTarget.dataset.key,index=this.data.fields.findIndex(row=>row.key===key);if(index<0)return;
    this.values[key]=event.detail.value;this.setData({['fields['+index+'].value']:event.detail.value});this.changed();if(this.kind==='position'&&key==='symbol'){clearTimeout(this.identityTimer);this.identitySequence=(this.identitySequence||0)+1;this.identityTimer=setTimeout(()=>this.identify(),450);}},
  select(event){const index=Number(event.currentTarget.dataset.index),choice=Number(event.detail.value),row=this.data.fields[index];if(!row||!row.options[choice])return;
    this.values[row.key]=row.options[choice].value;this.setData({['fields['+index+'].value']:this.values[row.key],['fields['+index+'].index']:choice});
    if(this.kind==='position'&&row.key==='market'){
      const currency=defaultCurrency(this.values.market),currencyIndex=this.data.fields.findIndex(field=>field.key==='currency');
      this.values.currency=currency;
      this.setData({['fields['+currencyIndex+'].value']:currency});
      if(!this.identifier){const costIndex=this.data.fields.findIndex(field=>field.key==='cost_currency');this.values.cost_currency=currency;this.setData({['fields['+costIndex+'].value']:currency,['fields['+costIndex+'].index']:this.data.fields[costIndex].options.findIndex(option=>option.value===currency)});}
      this.identify();
    }
    this.changed();},
  async identify(){const request=this.identitySequence=(this.identitySequence||0)+1;if(!this.values.symbol)return;this.setData({identityStatus:'正在核验正式名称…'});try{const row=await require('../../services/securities').resolve(this.values.market,this.values.symbol);if(!this.active||request!==this.identitySequence)return;
    for(const key of ['name','currency']){this.values[key]=row[key];const index=this.data.fields.findIndex(field=>field.key===key);this.setData({['fields['+index+'].value']:row[key]});}this.setData({identityStatus:row.source+' · '+(row.as_of||'本次核验')});this.changed();
  }catch(error){if(this.active&&request===this.identitySequence)this.setData({identityStatus:error.message});}},
  changed(){this.dirty=true;clearTimeout(this.draftTimer);this.draftTimer=setTimeout(()=>this.saveDraft(),350);},
  changeGroup(event){const index=Number(event.detail.value),group=this.data.groups[index];if(!group)return;
    if(wx.hideKeyboard)wx.hideKeyboard();this.setData({groupIndex:index,activeGroup:group.key});if(wx.pageScrollTo)wx.pageScrollTo({scrollTop:0,duration:0});},
  nextGroup(){this.changeGroup({detail:{value:(this.data.groupIndex+1)%this.data.groups.length}});},
  addEvidence(){if(this.data.evidence.length>=50)return wx.showToast({title:'最多保存 50 条证据',icon:'none'});this.setData({evidence:[...this.data.evidence,{role:'support',roleIndex:0,url:'',as_of:'',excerpt:''}]});this.changed();},
  evidenceInput(event){const index=Number(event.currentTarget.dataset.index),key=event.currentTarget.dataset.key;if(!this.data.evidence[index]||!['url','as_of','excerpt','role'].includes(key))return;
    const value=key==='role'?['support','counter','lead'][Number(event.detail.value)]:event.detail.value;
    this.setData({['evidence['+index+'].'+key]:value,...(key==='role'?{['evidence['+index+'].roleIndex']:Number(event.detail.value)}:{})});this.changed();},
  removeEvidence(event){this.setData({evidence:this.data.evidence.filter((_,index)=>index!==Number(event.currentTarget.dataset.index))});this.changed();},
  payload(){const input={...this.base,...this.values,evidence:this.data.evidence,scenarios:{}};
    if(this.kind==='card')for(const stance of STANCES)input.scenarios[stance]=Object.fromEntries(['thesis','conditions','invalidation'].map(key=>[key,input[stance+'_'+key]||'']));return input;},
  saveDraft(){clearTimeout(this.draftTimer);if(this.dirty&&this.values)try{wx.setStorageSync(this.draftKey,{kind:this.kind,value:this.payload()});}catch(_){wx.showToast({title:'草稿未保存，请返回检查',icon:'none'});}},
  onShow(){this.active=true;if(this.kind==='position'&&this.values?.symbol)this.identify();},
  onHide(){this.active=false;this.saveRequest++;this.saveDraft();this.setData({saving:false});},
  onUnload(){this.onHide();if(wx.offKeyboardHeightChange&&this.keyboardListener)wx.offKeyboardHeightChange(this.keyboardListener);},
  async save(){
    if(this.data.saving||!this.values)return;const request=++this.saveRequest;this.setData({saving:true,error:''});
    try{
      const checkBook=()=>{if(this.portfolioId!==require('../../services/portfolio_books').selected())throw new Error('组合已切换，请返回并重新打开编辑页');};checkBook();
      const input=this.payload();
      if(this.kind==='card')w.saveCard({...input,id:this.identifier,base_version:this.base.version||0});
      if(this.kind==='position'){const row=await require('../../services/securities').resolve(input.market,input.symbol);if(!this.active||request!==this.saveRequest)return;checkBook();w.savePosition({...input,name:row.name,id:this.identifier});}
      if(this.kind==='account')w.saveAccount(input);
      if(this.kind==='social')w.saveSocial(input);
      if(this.kind==='inbox')w.saveInbox(input);
      if(this.kind==='watch'){
        if(this.identifier&&this.identifier!==input.key.toUpperCase())throw new Error('编辑时不能改变代码；请另行添加标的');w.saveWatch(input);
      }
      if(this.kind==='forecast'){
        const snapshot=await api.snapshot('market'),quote=snapshot.data.assets.find(row=>row.key===input.asset);
        if(!this.active||request!==this.saveRequest)return;
        checkBook();
        w.freeze(input,quote,{quote,news:snapshot.data.news.filter(row=>(row.topics||[]).includes(input.asset)).slice(0,5)});
      }
      this.dirty=false;clearTimeout(this.draftTimer);wx.removeStorageSync(this.draftKey);wx.showToast({title:'已保存到本设备',icon:'none'});
      nav.back(this.kind==='position'||this.kind==='account'?'/pages/portfolio/index':'/pages/research/index');
    }catch(error){if(this.active&&request===this.saveRequest){this.setData({error:error.message});wx.showToast({title:error.message,icon:'none',duration:3000});}}finally{if(this.active&&request===this.saveRequest)this.setData({saving:false});}
  },
  cancel(){wx.showModal({title:'放弃当前草稿？',content:'已保存的研究版本和仓位不会改变。',success:result=>{if(result.confirm){this.dirty=false;clearTimeout(this.draftTimer);wx.removeStorageSync(this.draftKey);nav.back(this.kind==='position'||this.kind==='account'?'/pages/portfolio/index':'/pages/research/index');}}});}
});
