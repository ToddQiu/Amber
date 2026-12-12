const w=require('../../services/workspace');
const nav=require('../../services/navigation');
const api=require('../../services/api');
const ref=require('../../static/research_reference');
const {catalog,dateTime,numeric}=require('../../services/presentation');
const newsEngine=require('../../services/news');
const companyLabels={business:'主营业务',monetization:'收入与商业模式（推断）',fundamentals:'经营驱动（推断）',moat:'竞争位置（推断）',
  valuation:'估值框架',macro:'宏观传导',strategic_fit:'CVC 合作价值',metrics:'待验证指标',risks:'风险'};
function section(label,value){const display=typeof value==='string'?value:JSON.stringify(value,null,2)||'未取得';return {label,value:display.length>30000?display.slice(0,30000)+'\n显示前 30000 字，完整原始记录可导出。':display};}
Page({
  data:{title:'详情',error:'',sections:[],sources:[],scenarios:[],versions:[],analyses:[],newsAnalyses:[],relatedNews:[],canEdit:false,canResearch:false,canRelatedResearch:false,canChart:false,canExport:false,private:false},
  onLoad(options){this.kind=nav.parameter(options.kind);this.identifier=nav.parameter(options.id);},
  onShow(){try{this.render();}catch(error){this.row=null;this.setData({title:'记录不可用',error:error.message,sections:[],sources:[],scenarios:[],versions:[],analyses:[],newsAnalyses:[],relatedNews:[],
    canEdit:false,canResearch:false,canRelatedResearch:false,canChart:false,canExport:false,private:false,target:''});}},
  render(){
    const kind=this.kind,identifier=this.identifier;let row,sections=[],sources=[],scenarios=[],extra={};
    if(kind==='news'){
      row=nav.allNews().find(row=>row.id===identifier);
      if(row){sections=[section('新闻线索',row.summary||row.title),section('影响对象与方向',row.impact_reason||row.analysis_summary||'原文和预期基准尚未核验，不凭标题自动判方向'),
        section('主营 / 事件范围',row.business||'事件对应主体仍需核验'),section('时间',dateTime(row.published_at)+' · '+(row.source||'来源未知'))];
        sources=[{title:'原文来源',url:row.url}];extra={canResearch:true,private:row.private===true,target:row.target||'',
          newsAnalyses:(row.assessments||[]).map(item=>({id:row.id+'@'+item.target,label:item.name+' · '+newsEngine.STANCES[item.stance]}))};}
    }
    if(kind==='news_analysis'){
      const [newsId,target]=identifier.split('@'),news=nav.allNews().find(item=>item.id===newsId);
      row=news&&(news.assessments||[]).find(item=>item.target===target);
      if(row){row={...row,name:row.name+' · 归属分析',facts:news.summary||news.title,published_at:news.published_at};sections=[section('规则判断',row.reason),section('主营 / 产品',row.business),
        section('依据范围',(news.analysis_scope||'标题与摘录')+' · '+news.analysis_engine+'\n发布 '+dateTime(news.published_at)+' · 收集 '+dateTime(news.collected_at)),
        section('语句归属与排除',row.clauses.map(clause=>'['+(clause.field==='title'?'标题':'摘录')+' · '+clause.status_label+'] '+clause.text).join('\n')),
        section('信号口径',row.direction===null?'没有可用方向信号，不用 0 代替未知': '未校准规则方向 '+numeric(row.direction,4)+' · 不是上涨概率，期限 '+row.horizon),
        section('风险与反证',row.risk_flags.join('\n'))];sources=[{title:news.title,url:news.url,published_at:news.published_at}];extra={canResearch:true,target,private:news.private===true};}
    }
    if(kind==='sentiment'){
      row=newsEngine.sentiment(api.news()).find(item=>item.id===identifier);
      if(row){sections=[section('主营 / 产品',row.business),section('过去 24 小时样本',newsEngine.summary(api.news(),identifier).text),
        section('覆盖范围','只统计本设备已取得的公开新闻；转载同标题去重。非全网/社交热度，缺失不按零情绪或中性计算。')];
        extra={canResearch:true,canChart:/^(US|HK|CN|KR|ASSET):/.test(identifier),target:identifier,
          relatedNews:row.items.map(item=>({...item,time:dateTime(item.published_at),stanceLabel:newsEngine.STANCES[item.stance]}))};}
    }
    if(kind==='company'){
      row=ref.landscape.companies.find(row=>row.id===identifier);
      if(row){sections=Object.entries(companyLabels).map(([key,label])=>section(label,row[key]));
        sources=row.sources;extra={canResearch:true,canRelatedResearch:true,canChart:!!row.ticker,target:row.ticker?'US:'+row.ticker:'COMPANY:'+row.id};
        sections.unshift(section('资料核对',ref.landscape.reviewed_at+' · '+ref.landscape.entities[row.entity]+' · '+(row.ticker||'非交易标的')));
        sections.push(section('资料性质',ref.landscape.method));}
    }
    if(kind==='card'||kind==='version'){
      const parts=identifier.split('@'),version=Number(parts[1]);
      row=kind==='version'?w.versions(parts[0]).find(row=>row.version===version):w.cards().find(row=>row.id===identifier);
      const isPrivate=!!row;
      if(!row&&kind==='card')row=((((api.cached('research')||{}).data||{}).items)||[]).find(row=>row.id===identifier);
      if(row){sections=Object.entries(w.FIELDS).map(([key,label])=>section(label,row[key]||'未填写'));
        sections.unshift(section('判断与期限',(w.STANCES[row.stance]||'待核验')+' · '+(row.horizon||'期限未填')+'\n资料截至 '+(row.data_as_of||'未填写')+'\n'+
          (row.assessment_status==='conditional'?'有条件研究':'资料不足')+'；预期基准 '+(row.expected_baseline?'研究者提供，未核验':'缺失，不认定超预期')));
        sources=row.evidence;extra={canEdit:isPrivate&&kind==='card',canResearch:!isPrivate,private:isPrivate,target:row.target,
          versions:isPrivate?w.versions(row.id).map(item=>({id:item.id+'@'+item.version,label:'v'+item.version+' · '+dateTime(item.observed_at)})):[]};}
    }
    if(kind==='fundamental'){
      row=ref.fundamentals.find(row=>row.symbol===identifier);
      if(row){sections=[section('资料口径',row.note||'SEC 年报参考快照')];for(const metric of Object.values(row.metrics||{}))sections.push(section(metric.label,
        numeric(metric.value,metric.unit==='USD/shares'?2:0)+' '+metric.unit+'\n报告期 '+metric.start+' → '+metric.end+' · 申报 '+metric.filed+'\n同比 '+(metric.growth_pct===null?'无有效基准':numeric(metric.growth_pct)+'%')));
        sources=[{title:'SEC 原始记录',url:row.source_url}];extra={canResearch:true,canChart:true,target:'US:'+row.symbol};}
    }
    if(kind==='earning'){
      row=ref.earnings.items.find(row=>row.symbol===identifier);
      if(row){sections=[section('财报发布日期',row.date_conflict?'公开来源冲突，请核对公司公告':row.earnings_date||'日期未取得'),
        section('发布时段',row.session||'未取得'),section('资料口径','公开预计日期，非公司确认。日期按美国东部日历，盘后可能对应中国次日。\n快照取得 '+dateTime(ref.earnings.collected_at)),
        section('行业',row.industry||row.sector||'待核验'),section('成交额估算',numeric(row.dollar_volume,0)+' USD；非实时成交额')];sources=row.sources;extra={canResearch:true,canChart:true,target:'US:'+row.symbol};}
    }
    if(kind==='forecast'){
      row=w.read().forecasts.find(row=>row.id===identifier);
      if(row){sections=[section('冻结判断',(w.STANCES[row.stance]||'待核验')+' · '+row.horizon+'\n'+row.note),section('冻结基准',row.reference+' · '+row.source+'\n来源时间 '+dateTime(row.quote_time)+'\n冻结 '+dateTime(row.created_at)+' → 到期 '+dateTime(row.due_at)),
        section('结果',row.status==='evaluated'?row.actual_pct.toFixed(4)+'% · 来源时间 '+dateTime(row.outcome_time)+'\n'+(row.hit===null?'中性记录不计方向命中率':row.hit?'方向相符':'方向不符'):row.status==='missing'?'到期缺少有效报价，不计入成绩':'等待同源到期报价'),
        section('冻结输入（不可改写）',row.inputs)];
        if(row.policy)sections.push(section('冻结的纸上成本政策','单边费用 '+row.policy.fee_bps+' bp · 单边滑点 '+row.policy.slippage_bps+' bp\n'+row.cohort+'；不是实际交易'));
        if(row.paper)sections.push(section('纸上结果','方向毛收益 '+numeric(row.paper.gross_return_pct,4)+'%\n扣成本净收益 '+numeric(row.paper.net_return_pct,4)+'%\n不含税、资金费与借券费'));
        sections.push(section('研究者主观概率',typeof row.up_probability==='number'?numeric(row.up_probability,4)+' · 未校准，不是模型预测概率':'未填写，不纳入 Brier / 校准统计'));
        extra.private=true;}
    }
    if(kind==='stat'){
      row=w.statistics().find(item=>item.asset+':'+item.horizon+':'+item.cohort===identifier);
      if(row){row={...row,name:row.asset+' · '+row.horizon};sections=[section('验证分组',row.cohort+'\n共 '+row.total+' 条 · 到期核对 '+row.resolved+' · 方向样本 '+row.evaluated+' · 等待 '+row.pending+' · 缺失 '+row.missing),
        section('方向与纸上收益','方向命中率 '+numeric(row.hit_rate)+'%\n平均毛收益 '+numeric(row.gross_return_pct,4)+'%\n平均扣成本净收益 '+numeric(row.net_return_pct,4)+'% · '+row.trades+' 个方向纸上样本'),
        section('概率评分','研究者主观概率样本 '+row.probability_samples+'\nBrier '+numeric(row.brier,4)+' · 恒定 0.5 基线 '+numeric(row.baseline_brier,4)+'\n越小越好；不是校准后上涨概率；不把缺失记为预测错误'),
        section('可靠性分箱',row.calibration.filter(item=>item.count).map(item=>numeric(item.low,1)+'–'+numeric(item.high,1)+' · '+item.count+' 个 · 平均主观值 '+numeric(item.predicted,4)+' · 实际上涨比例 '+numeric(item.actual,4)).join('\n')||'没有填写主观概率的核对样本'),
        section('边界','样本平均收益，不是累积账户收益。中性不纳入方向命中和交易均值；缺失不回填，不混合不同成本政策。')];extra.private=true;}
    }
    if(kind==='input'){
      row=w.read().inputs.find(row=>row.id===identifier);if(row){const data=row.payload||row;
        sections=[section('记录信息',row.archive_kind==='forecast'?'桌面前向 · '+data.asset+' · '+data.horizon+'\n冻结 '+dateTime(data.created_at)+' → 到期 '+dateTime(data.due_at):
          (data.kind||row.archive_kind||'原始记录')+' · '+(data.identity||'')+'\n收到 '+dateTime(data.observed_at||row.subtitle)+' · v'+(data.version||row.version||1)),section('原始输入',data.payload||data.inputs||data)];
        if(row.archive_kind==='forecast')sections.push(section('冻结信号与政策',{signal:data.signal,policy:data.policy,engine:data.engine,cohort:data.cohort}),section('桌面入场观测',data.entry),section('桌面已记录结果',data.outcome));
        extra={private:true,canExport:true,analyses:(data.analyses||[]).map((analysis,index)=>({id:row.id+'@'+index,label:(analysis.engine||'分析')+' · '+dateTime(analysis.completed_at)}))};
        if(data.payload&&w.safeUrl(data.payload.url))sources=[{title:'原始来源',url:data.payload.url}];
      }
    }
    if(kind==='analysis'){
      const [inputId,index]=identifier.split('@'),input=w.read().inputs.find(row=>row.id===inputId);
      row=input&&(input.payload.analyses||[])[Number(index)];
      if(row){row={...row,name:'原始分析 · '+row.engine};sections=[section('分析时间与主体',(row.target||'主体未知')+'\n开始 '+dateTime(row.started_at)+' → 完成 '+dateTime(row.completed_at)),
        section('原始判断输出',row.output),section('分析引擎与版本',row.metadata),section('口径','桌面当时实际保存的分析，非手机重新生成。新闻情绪不等于定时预测或校准上涨概率。')];extra={private:true,canExport:true};}
    }
    if(kind==='instrument'||kind==='asset'||kind==='position'){
      const position=kind==='position'?w.read().positions.find(row=>row.id===identifier):null;
      const target=position?position.market+':'+position.symbol:kind==='asset'?'ASSET:'+identifier:identifier;
      row=catalog().find(item=>item.key===target||item.symbol===target.split(':')[1])||position||
        (/^(US|CN|HK|KR|FUND|ASSET):[A-Z0-9.^=_-]{1,24}$/.test(target)?{name:target,brief:'主营 / 产品资料尚未取得；可在研究中补充来源，不填充推测简介。'}:null);
      if(row){sections=[section('主营 / 产品',row.brief||row.business||'资料待补充')];sources=[{title:'资料来源',url:row.url}];
        extra.relatedNews=nav.allNews().filter(item=>item.target===target||(item.assessments||[]).some(assessment=>assessment.target===target)).slice(0,20)
          .map(item=>({...item,time:dateTime(item.published_at),stanceLabel:newsEngine.STANCES[((item.assessments||[]).find(assessment=>assessment.target===target)||item).stance]||'待核验'}));
        const quote=((((api.cached('market')||{}).data||{}).assets)||[]).find(item=>'ASSET:'+item.key===target);
        if(quote)sections.push(section('报价',numeric(quote.price)+' '+quote.unit+'\n'+quote.source+' · '+dateTime(quote.price_time)+'\n'+quote.quote_note));
        if(kind==='asset'){
          const news=nav.allNews().filter(item=>(item.topics||[]).includes(identifier)&&Date.now()-new Date(item.published_at).getTime()<=86400000);
          const daily=newsEngine.summary(news,target);sections.push(section('过去 24 小时线索',daily.text+'\n'+daily.coverage));
          const card=((api.cached('research')||{}).data||{}).items;
          const related=(card||[]).find(item=>item.target===target);if(related){scenarios=Object.entries(w.STANCES).map(([key,label])=>({label,...related.scenarios[key]}));
            sections.push(section('未来 24 小时观察',related.macro+'\n没有校准预测模型，不输出上涨概率。'));}
          sources.push(...news.slice(0,10).map(item=>({title:item.title,url:item.url,published_at:item.published_at})));
        }
        extra={...extra,canResearch:true,canChart:/^(US|CN|HK|KR|FUND|ASSET):/.test(target),target,private:!!position,canEdit:!!position};}
    }
    if(!row)throw new Error('记录未找到或公开缓存已更新，请返回列表重新打开');
    const earnings=require('../../services/earnings').label(extra.target||row.target||(row.ticker?'US:'+row.ticker:row.market&&row.symbol?row.market+':'+row.symbol:''));
    if(earnings)sections.unshift(section('财报提示',earnings+'\n快照收集 '+dateTime(ref.earnings.collected_at)));
    if(row.scenarios)scenarios=Object.entries(w.STANCES).map(([key,label])=>({label,...row.scenarios[key]}));
    this.row=row;
    this.setData({title:row.name||row.company||row.title||row.asset||'研究详情',sections,sources:(sources||[]).filter(item=>w.safeUrl(item.url)).map(item=>({...item,
      title:item.title||(item.role==='counter'?'反证':item.role==='lead'?'待核验线索':'证据'),time:item.as_of||item.published_at||''})),scenarios,...extra,error:''});
    wx.setNavigationBarTitle({title:kind==='news'?'新闻详情':'研究详情'});
  },
  source(event){const source=this.data.sources[Number(event.currentTarget.dataset.index)];if(!source)return;
    wx.setClipboardData({data:source.url,success:()=>wx.showModal({title:'原文链接已复制',content:'第三方原文未获得微信内嵌网页授权，请在浏览器打开。此页不冒充已抓取的全文。',showCancel:false}),
      fail:()=>wx.showToast({title:'复制失败，请重试',icon:'none'})});},
  edit(){nav.editor(this.kind==='position'?'position':'card',this.row.id);},
  relatedResearch(){if(this.kind==='company')nav.research(this.data.target);},
  createResearch(){const row=this.row,company=this.kind==='company',token=w.id('draft');
    const seed={name:row.name||row.company||row.title,target:this.data.target||row.target||(row.symbol?'US:'+row.symbol:''),
      kind:company&&row.entity!=='listed'?'cvc':(this.kind==='asset'?'asset':'stock'),stance:'neutral',business:row.business||row.brief||'',
      data_as_of:(row.data_as_of||row.published_at||(company?ref.landscape.reviewed_at:'')).slice(0,10),facts:row.facts||(company?row.business:row.title)||'',
      fundamentals:row.fundamentals||'',valuation:row.valuation||'',macro:row.macro||'',risks:row.risks||'',strategic_fit:row.strategic_fit||'',
      scenarios:row.scenarios||{},evidence:this.data.sources.map(item=>({role:['news','news_analysis','sentiment'].includes(this.kind)?'lead':item.role||'support',url:item.url,as_of:(item.time||'').slice(0,10),excerpt:item.excerpt||row.business||row.title||item.title}))};
    try{wx.setStorageSync('signal.draft.'+token,seed);nav.go('/pages/editor/index?kind=card&seed='+token);}
    catch(error){wx.showToast({title:'未能建立研究草稿，请检查本机存储',icon:'none'});}},
  retry(){this.onShow();},
  back(){nav.back();},
  chart(){nav.go('/pages/chart/index?target='+encodeURIComponent(this.data.target));},
  version(event){nav.detail('version',event.currentTarget.dataset.id);},
  analysis(event){nav.detail('analysis',event.currentTarget.dataset.id);},
  newsAnalysis(event){nav.detail('news_analysis',event.currentTarget.dataset.id);},
  news(event){nav.detail('news',event.currentTarget.dataset.id);},
  exportRecord(){wx.showModal({title:'导出当前个人原始记录？',content:'包含当前记录的完整输入与分析。只生成本地文件；分享会交给接收者。',success:result=>{
    if(result.confirm)require('../../services/files').exportFile('signal-private-record.json',JSON.stringify(this.row,null,2));}});},
  onShareAppMessage(){return this.data.private?{title:'STock · 公司与市场研究',path:'/pages/research/index'}:
    {title:this.data.title,path:['news','news_analysis','sentiment'].includes(this.kind)?'/pages/overview/index':'/pages/detail/index?kind='+this.kind+'&id='+encodeURIComponent(this.identifier)};}
});
