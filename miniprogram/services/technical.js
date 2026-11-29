// Same SMA, EMA, Wilder RSI, MACD and population-variance BOLL formulas as desktop portfolio_chart.py.
function ema(values,period){const output=[values[0]],multiplier=2/(period+1);for(const value of values.slice(1))output.push((value-output[output.length-1])*multiplier+output[output.length-1]);return output;}
function rsi(values,period=14){
  if(values.length<=period)return null;const gains=[],losses=[];
  for(let i=1;i<values.length;i++){const difference=values[i]-values[i-1];gains.push(Math.max(difference,0));losses.push(Math.max(-difference,0));}
  let gain=gains.slice(0,period).reduce((sum,value)=>sum+value,0)/period,loss=losses.slice(0,period).reduce((sum,value)=>sum+value,0)/period;
  for(let i=period;i<gains.length;i++){gain=(gain*(period-1)+gains[i])/period;loss=(loss*(period-1)+losses[i])/period;}
  return loss===0?gain>0?100:50:100-100/(1+gain/loss);
}
function analyze(points){
  const values=points.map(row=>row.close),latest=values[values.length-1],mean=period=>values.length<period?null:values.slice(-period).reduce((sum,value)=>sum+value,0)/period;
  const rows=[5,20,60].map(period=>{const value=mean(period);return {label:'MA'+period,value,note:value===null?'样本不足':latest>=value?'报价在均线上方；仅技术描述':'报价在均线下方；仅技术描述'};});
  const strength=rsi(values);rows.push({label:'RSI14',value:strength,note:strength===null?'样本不足':strength>=70?'动量偏强 / 超买区，不等于将要下跌':strength<=30?'动量偏弱 / 超卖区，不等于将要上涨':'动量在中间区间'});
  if(values.length>=26){const fast=ema(values,12),slow=ema(values,26),line=fast.map((value,index)=>value-slow[index]),signal=ema(line,9);
    rows.push({label:'MACD DIF',value:line[line.length-1],note:'12 / 26 EMA 差值'},
      {label:'MACD DEA',value:signal[signal.length-1],note:'DIF 的 9 EMA'},
      {label:'MACD 柱',value:line[line.length-1]-signal[signal.length-1],note:'DIF - DEA，沿用电脑版未乘 2 口径'});
  }
  const middle=mean(20);
  if(middle!==null){const deviation=Math.sqrt(values.slice(-20).reduce((sum,value)=>sum+(value-middle)**2,0)/20);
    rows.push({label:'BOLL 上轨',value:middle+2*deviation,note:'20 期，2 倍总体标准差'},
      {label:'BOLL 中轨',value:middle,note:'20 期均值'}, {label:'BOLL 下轨',value:middle-2*deviation,note:'20 期，2 倍总体标准差'});
  }
  return rows;
}
module.exports={analyze,rsi,ema};
