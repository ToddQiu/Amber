const api = require('./api');
const {newsId} = require('./identifiers');
let lastNavigation = {url:'', at:0};
let researchTarget = '';
let validationTab = '';
function validation(tab) {
  if(!['forecasts','inputs','stats'].includes(tab))return;
  validationTab=tab;
  wx.switchTab({url:'/pages/research/index',fail:()=>{validationTab='';wx.showToast({title:'回测记录未打开，请重试',icon:'none'});}});
}
function takeValidationTab() {const tab=validationTab;validationTab='';return tab;}
function research(target) {
  if(!require('./validation').target(target))return;
  researchTarget=target;
  wx.switchTab({url:'/pages/research/index',fail:()=>{researchTarget='';wx.showToast({title:'研究页面未打开，请重试',icon:'none'});}});
}
function takeResearchTarget() {const target=researchTarget;researchTarget='';return target;}
function parameter(value,limit=512) {
  if(typeof value!=='string')return '';
  try{const decoded=decodeURIComponent(value);return decoded.length<=limit?decoded:'';}catch(_){return '';}
}
function go(url) {
  if(lastNavigation.url===url&&Date.now()-lastNavigation.at<500)return;
  lastNavigation={url,at:Date.now()};
  const pages=typeof getCurrentPages==='function'?getCurrentPages():[];
  // WeChat caps the page stack; keep the current task reachable after deep research browsing.
  const navigate=pages.length>=9&&wx.redirectTo?wx.redirectTo:wx.navigateTo;
  try{navigate({url,fail:()=>{lastNavigation={url:'',at:0};wx.showToast({title:'页面未打开，请返回后重试',icon:'none'});}});}
  catch(error){lastNavigation={url:'',at:0};wx.showToast({title:'页面未打开，请稍后重试',icon:'none'});}
}
function back(fallback='/pages/research/index') {wx.navigateBack({fail:()=>wx.switchTab({url:fallback})});}
function detail(kind, identifier) { go('/pages/detail/index?kind='+encodeURIComponent(kind)+'&id='+encodeURIComponent(identifier)); }
function editor(kind, identifier = '') { go('/pages/editor/index?kind='+kind+'&id='+encodeURIComponent(identifier)); }
function allNews() {
  const unique = new Map();
  for (const row of api.news()) unique.set(newsId(row),{...row,id:newsId(row)});
  const inbox=new Map();for(const row of require('./workspace').read().inputs.filter(row=>row.archive_kind==='manual_news'))inbox.set(row.payload.url,row);
  for(const row of inbox.values())unique.set(newsId(row.payload),{...row.payload,id:newsId(row.payload),input_id:row.id});
  return [...unique.values()].sort((a,b)=>(b.published_at||'').localeCompare(a.published_at||''));
}
module.exports={go,back,parameter,detail,editor,newsId,allNews,research,takeResearchTarget,validation,takeValidationTab};
