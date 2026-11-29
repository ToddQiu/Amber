const quotes=require('../../services/quotes');
const {dateTime,numeric}=require('../../services/presentation');
Page({
  data:{target:'',name:'',modes:[{key:'intraday',label:'1 分钟 K'},{key:'daily',label:'日 K'},{key:'weekly',label:'周 K'}],mode:'daily',loading:false,error:'',cached:false,hasChart:false,note:'',source:'',latest:'',indicators:[],windowStart:0,windowMax:0},
  onLoad(options){const target=require('../../services/navigation').parameter(options.target,128);let saved={};try{saved=wx.getStorageSync('signal.chart.preferences')||{};}catch(_){}
    const mode=saved[target];this.setData({target,mode:this.data.modes.some(row=>row.key===mode)&&!(target.startsWith('FUND:')&&mode==='intraday')?mode:target.startsWith('FUND:')?'daily':'intraday',
    modes:this.data.modes.map(row=>({...row,disabled:target.startsWith('FUND:')&&row.key==='intraday'}))});},
  onShow(){this.visible=true;if(this.ready)this.load();this.schedule();},onHide(){this.visible=false;this.requestId=(this.requestId||0)+1;clearInterval(this.timer);},
  onReady(){this.ready=true;this.load();this.schedule();},onUnload(){this.ready=false;this.onHide();},
  onResize(){if(this.result)this.draw();},
  onPullDownRefresh(){return this.load().finally(()=>wx.stopPullDownRefresh());},
  schedule(){clearInterval(this.timer);if(this.ready&&this.visible&&this.data.mode==='intraday')this.timer=setInterval(()=>{if(!this.data.loading)this.load();},60000);},
  modeChange(event){const mode=event.currentTarget.dataset.key;if(!this.data.modes.some(row=>row.key===mode&&!row.disabled))return;this.followLatest=true;this.setData({mode,windowStart:0,windowMax:0});
    try{const saved=wx.getStorageSync('signal.chart.preferences')||{};wx.setStorageSync('signal.chart.preferences',Object.fromEntries([...Object.entries(saved).filter(([key])=>key!==this.data.target),[this.data.target,mode]].slice(-100)));}catch(_){wx.showToast({title:'图表周期记忆保存失败',icon:'none'});}this.load();this.schedule();},
  display(result,cached){this.result=result;this.renderedKey=this.data.target+'|'+this.data.mode;const points=result.points,latest=points[points.length-1];
    this.setData({cached,hasChart:true,name:result.name||this.data.target,source:result.source,note:result.note,latest:numeric(latest.close)+' · '+dateTime(latest.time),
      indicators:require('../../services/technical').analyze(points).map(row=>({...row,value:numeric(row.value)}))});this.draw();},
  async load(){const requestId=this.requestId=(this.requestId||0)+1,target=this.data.target,mode=this.data.mode,key=target+'|'+mode;
    this.setData({loading:true,error:''});
    if(this.renderedKey!==key){const saved=quotes.cachedChart(target,mode);if(saved)this.display(saved,true);
      else{this.result=null;this.displayPoints=null;this.setData({hasChart:false,cached:false,latest:'',source:'',note:'',indicators:[],windowMax:0});if(this.ready)this.clear();}}
    try{const result=await quotes.chart(target,mode);if(!this.ready||requestId!==this.requestId)return;
      if(result.points.length<2)throw new Error('有效历史点不足，无法绘图');quotes.rememberChart(target,mode,result);this.display(result,false);
    }catch(error){if(this.ready&&requestId===this.requestId){const retained=!!this.result&&this.renderedKey===key;
      this.setData({error:error.message,cached:retained,hasChart:retained});}}
    finally{if(this.ready&&requestId===this.requestId)this.setData({loading:false});}},
  clear(){wx.createCanvasContext('prices',this).draw();},
  draw(){const result=this.result;if(!result)return;
    wx.createSelectorQuery().in(this).select('#prices').boundingClientRect(rect=>{
      if(!rect||!this.ready||this.result!==result)return;const ctx=wx.createCanvasContext('prices',this),width=rect.width,height=240,pad=28;
      const count=this.data.mode==='intraday'&&!result.lineOnly?Math.max(30,Math.floor((width-pad*2)/6)):180,max=Math.max(0,result.points.length-count);
      const start=this.followLatest===false?Math.min(max,this.data.windowStart):max,points=result.points.slice(start,start+count);this.width=width-2*pad;
      this.setData({windowStart:start,windowMax:max});
      const values=points.flatMap(row=>[row.low||row.close,row.high||row.close]),low=Math.min(...values),high=Math.max(...values),span=Math.max(high-low,Math.abs(high)*0.001,0.001);
      const x=index=>result.lineOnly?pad+index*this.width/Math.max(1,points.length-1):pad+(index+0.5)*this.width/points.length,y=value=>height-pad-(value-low)*(height-pad*2)/span;
      ctx.setFillStyle('#ffffff');ctx.fillRect(0,0,width,height);ctx.setStrokeStyle('#e0e4eb');ctx.setLineWidth(1);
      for(let i=0;i<4;i++){const top=pad+i*(height-pad*2)/3;ctx.beginPath();ctx.moveTo(pad,top);ctx.lineTo(width-pad,top);ctx.stroke();}
      if(result.lineOnly){ctx.setStrokeStyle('#285bb1');ctx.setLineWidth(1.8);ctx.beginPath();points.forEach((row,i)=>i?ctx.lineTo(x(i),y(row.close)):ctx.moveTo(x(i),y(row.close)));ctx.stroke();}
      else{const candleWidth=Math.max(1,Math.min(8,(width-pad*2)/points.length*0.7));points.forEach((row,i)=>{const color=row.close>=row.open?'#167459':'#b9384c';ctx.setStrokeStyle(color);ctx.setFillStyle(color);ctx.beginPath();ctx.moveTo(x(i),y(row.high));ctx.lineTo(x(i),y(row.low));ctx.stroke();ctx.fillRect(x(i)-candleWidth/2,Math.min(y(row.open),y(row.close)),candleWidth,Math.max(1,Math.abs(y(row.open)-y(row.close))));});}
      ctx.draw();this.displayPoints=points;this.xAt=x;
    }).exec();
  },
  windowChange(event){const value=Number(event.detail.value);if(!Number.isFinite(value))return;this.followLatest=value>=this.data.windowMax;this.setData({windowStart:Math.max(0,Math.min(this.data.windowMax,value))});this.draw();},
  latestWindow(){this.followLatest=true;this.draw();},
  inspect(event){const points=this.displayPoints;if(!points||!points.length||!Number.isFinite(event.detail.x)||!this.xAt)return;const point=points[Math.max(0,Math.min(points.length-1,Math.round((event.detail.x-this.xAt(0))/Math.max(1,this.xAt(points.length-1)-this.xAt(0))*(points.length-1))))];
    this.setData({latest:dateTime(point.time)+' · 收 '+numeric(point.close)+(point.open?' · 开 '+numeric(point.open)+' · 高 '+numeric(point.high)+' · 低 '+numeric(point.low):'')});}
});
