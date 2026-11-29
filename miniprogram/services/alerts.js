const w=require('./workspace');
function observe(quotes){
  const observations=wx.getStorageSync('signal.alert.observations')||{};
  const value=w.read(),settings=value.alertSettings,newAlerts=[];
  for(const quote of quotes.filter(row=>['GOLD','BTC'].includes(row.key)&&row.quote_status==='live'&&row.price>0)){
    const at=new Date(quote.price_time).getTime();if(!Number.isFinite(at)||Math.abs(Date.now()-at)>120000)continue;
    const history=Array.isArray(observations[quote.key])?observations[quote.key]:[];
    if(history.some(row=>row.time===quote.price_time))continue;
    const recent=history.filter(row=>at-new Date(row.time).getTime()<=5*60000&&at>new Date(row.time).getTime()&&row.source===quote.source);
    const base=recent[0];
    if(settings.enabled&&base){const change=(quote.price/base.close-1)*100,threshold=quote.key==='GOLD'?settings.gold:settings.btc;
      const last=value.alerts.filter(row=>row.asset===quote.key).slice(-1)[0];
      if(Math.abs(change)>=threshold&&(!last||at-new Date(last.time).getTime()>5*60000)){
        const row={id:w.id('alert'),asset:quote.key,time:quote.price_time,price:quote.price,change,source:quote.source,reason:'五分钟实际观测涨跌超过阈值，新闻原因待核验'};
        value.alerts.push(row);newAlerts.push(row);
      }
    }
    observations[quote.key]=[...recent,{time:quote.price_time,close:quote.price,source:quote.source}].slice(-20);
    if(quote.key==='GOLD'){
      const gold=wx.getStorageSync('signal.gold.observations')||[];
      wx.setStorageSync('signal.gold.observations',[...gold.filter(row=>row.time!==quote.price_time&&at-new Date(row.time).getTime()<7*86400000),{time:quote.price_time,close:quote.price}].slice(-600));
    }
  }
  wx.setStorageSync('signal.alert.observations',observations);
  if(newAlerts.length){value.alerts=value.alerts.slice(-100);w.write(value);wx.showModal({title:'黄金 / BTC 异动',content:newAlerts.map(row=>row.asset+' '+row.change.toFixed(2)+'% · '+row.reason).join('\n'),showCancel:false});}
  return newAlerts;
}
module.exports={observe};
