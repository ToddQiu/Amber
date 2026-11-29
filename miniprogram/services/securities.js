const reference=require('../static/research_reference');
const products=require('../static/security_products');
const attempts=new Map();let profileTask=null;
const defaults={US:'USD',CN:'CNY',HK:'HKD',KR:'KRW',FUND:'CNY',ASSET:'USD'};
const KEY='signal.security-identities.v1';
function normalize(market,symbol){
  market=String(market||'').trim().toUpperCase();symbol=String(symbol||'').trim().toUpperCase();
  if(!defaults[market])throw new Error('市场无效');
  if(market==='ASSET'){if(!['GOLD','BTC','OIL','US5Y'].includes(symbol))throw new Error('资产代码无效');return {market,symbol,currency:'USD'};}
  if(market==='US'){if(!/^[A-Z][A-Z0-9.-]{0,23}$/.test(symbol))throw new Error('美股代码格式无效');}
  else {
    const match=/^(\d{1,6})(?:\.([A-Z]{2}))?$/.exec(symbol),suffixes={CN:['SS','SZ','BJ'],HK:['HK'],KR:['KS','KQ'],FUND:[]};
    if(!match||!Number(match[1])||match[2]&&!suffixes[market].includes(match[2]))throw new Error('证券代码与市场不匹配');
    if(['CN','FUND'].includes(market)&&match[1].length!==6||market==='HK'&&match[1].length>5)throw new Error('证券代码位数无效');
    let code=String(Number(match[1])).padStart(market==='HK'?4:6,'0');
    symbol=market==='FUND'?code:code+'.'+(match[2]||(market==='HK'?'HK':market==='KR'?'KS':/^[569]/.test(code)?'SS':/^[48]/.test(code)?'BJ':'SZ'));
  }
  return {market,symbol,currency:defaults[market]};
}
function cached(market,symbol){
  const id=normalize(market,symbol);
  if(market==='ASSET')return {...id,name:{GOLD:'黄金',BTC:'Bitcoin',OIL:'WTI原油',US5Y:'五年期美债收益率'}[symbol],source:'STock 资产目录'};
  const row=reference.earnings.items.find(r=>r.market===id.market&&r.symbol===id.symbol);
  const product=products.find(r=>r.market===id.market&&r.symbol===id.symbol);
  const saved=wx.getStorageSync(KEY)||[];
  const live=Array.isArray(saved)?saved.find(r=>r.market===id.market&&r.symbol===id.symbol&&r.source&&r.name):null;
  if(!row&&!product&&!live)return null;
  return {...(row?{...row,source:'TradingView 公开目录',as_of:reference.earnings.collected_at,asset_type:'stock'}:{}),...product,...live,...id};
}
async function resolve(market,symbol){
  const id=normalize(market,symbol),known=cached(id.market,id.symbol);if(known)return known;
  const quotes=require('./quotes');let row;
  if(market==='FUND'){row=(await quotes.searchFunds(id.symbol)).find(r=>r.symbol===id.symbol);if(row)row={...row,source:'天天基金公开目录'};}
  else {
    if(['CN','HK'].includes(id.market))try{row=await require('./public_quotes').fetchQuote(id.market,id.symbol);}catch(_){}
    if(!row)try{const response=await quotes.chart(id.market+':'+id.symbol,'daily');row=response.quote;}catch(error){if(id.market!=='US')throw error;row=await require('./public_quotes').fetchQuote(id.market,id.symbol);}
  }
  if(!row||!row.name||row.name===id.symbol||row.currency&&row.currency!==id.currency)throw new Error('未能确认正式名称和币种，请重试；不能保存自定义名称');
  const result={...row,...id,as_of:new Date().toISOString()};
  const saved=wx.getStorageSync(KEY)||[];wx.setStorageSync(KEY,[...(Array.isArray(saved)?saved:[]).filter(r=>r.market!==id.market||r.symbol!==id.symbol),result].slice(-200));
  return result;
}
function refreshProfiles(positions){
  if(profileTask)return profileTask;
  const due=new Map(),now=Date.now();
  for(const row of positions){let id;try{id=normalize(row.market,row.symbol);}catch(_){continue;}
    if(!['US','CN','HK','KR'].includes(id.market))continue;
    const key=id.market+':'+id.symbol,known=cached(id.market,id.symbol)||{},last=Math.max(Date.parse(known.classification_as_of)||0,attempts.get(key)||0);
    if(now-last>=(known.classification_error||!known.classification_as_of?3600000:86400000)){due.set(key,id);attempts.set(key,now);}
  }
  if(!due.size)return Promise.resolve();
  profileTask=(async()=>{
    for(const market of ['US','CN','HK','KR']){
      const ids=[...due.values()].filter(r=>r.market===market);
      for(let start=0;start<ids.length;start+=50){
        const batch=ids.slice(start,start+50),names=batch.map(r=>market==='US'?r.symbol:market==='HK'?String(Number(r.symbol.split('.')[0])):r.symbol.split('.')[0]);
        const found=new Map();let error='来源未返回可核验分类，保留已有资料';
        try{
          const body={filter:[{left:'name',operation:'in_range',right:names}],columns:['name','description','sector','industry','type','currency'],range:[0,batch.length*4]};
          const region={US:'america',CN:'china',HK:'hongkong',KR:'korea'}[market];
          const response=await require('./api').readSource('https://scanner.tradingview.com/'+region+'/scan',86400000,{body,recheck:true});
          if(!Array.isArray(response.data?.data))throw new Error('分类来源格式无效');
          for(const row of response.data.data){
            if(!Array.isArray(row.d)||row.d.length!==6)continue;
            const [exchange,code]=String(row.s||'').split(':'),[name,description,sector,industry,type,currency]=row.d;
            const allowed={US:['NASDAQ','NYSE','AMEX','CBOE'],CN:['SSE','SZSE','BSE'],HK:['HKEX'],KR:['KRX']}[market];
            if(!allowed.includes(exchange)||code!==name||currency!==defaults[market]||typeof description!=='string'||!description.trim()||!['stock','dr','fund'].includes(type))continue;
            let id;try{id=normalize(market,code+({SSE:'.SS',SZSE:'.SZ',BSE:'.BJ'}[exchange]||''));}catch(_){continue;}
            if(market==='KR'){const matching=batch.filter(r=>r.symbol.split('.')[0]===code);if(matching.length===1)id=matching[0];}
            if(!batch.some(r=>r.symbol===id.symbol))continue;
            const known=cached(market,id.symbol)||{};if(known.exchange&&known.exchange!==exchange)continue;
            const fund=type==='fund';if(!fund&&(!sector||!industry))continue;
            const asset_type=fund?(['etf','etn','fund'].includes(known.asset_type)?known.asset_type:/\bETN\b/.test(description)?'etn':/\bETF\b/.test(description)?'etf':'fund'):'stock';
            const source_url='https://www.tradingview.com/symbols/'+row.s.replace(':','-')+'/';
            const value={...known,...id,name:description,exchange,asset_type,sector:fund?null:sector,industry:fund?null:industry,source:'TradingView 公开目录',source_url,as_of:response.fetchedAt,
              classification_source:'TradingView 公开目录',classification_source_url:source_url,classification_as_of:response.fetchedAt,classification_error:''};
            found.set(id.symbol,found.has(id.symbol)?null:value);
          }
        }catch(_){error='分类来源暂不可用，保留已有资料';}
        const saved=wx.getStorageSync(KEY)||[],merged=new Map((Array.isArray(saved)?saved:[]).map(r=>[r.market+':'+r.symbol,r]));
        for(const id of batch){const known=cached(market,id.symbol),fresh=found.get(id.symbol);if(fresh||known)merged.set(market+':'+id.symbol,fresh||{...known,classification_error:error});}
        wx.setStorageSync(KEY,[...merged.values()].slice(-1000));
      }
    }
  })().finally(()=>{profileTask=null;});
  return profileTask;
}
module.exports={normalize,cached,resolve,refreshProfiles};
