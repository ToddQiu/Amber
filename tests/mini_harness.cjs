const path=require('node:path');
function fixture(){
  const storage=new Map(),requests=[],calls=[],modals=[];
  global.wx={getStorageSync:key=>storage.get(key),setStorageSync:(key,value)=>storage.set(key,JSON.parse(JSON.stringify(value))),removeStorageSync:key=>storage.delete(key),
    request:options=>requests.push(options),showModal:options=>modals.push(options),showToast:options=>calls.push(['toast',options]),
    navigateTo:options=>calls.push(['navigate',options]),navigateBack:options=>calls.push(['back',options]),switchTab:options=>calls.push(['tab',options]),
    setClipboardData:options=>calls.push(['clipboard',options]),setNavigationBarTitle:()=>{},showShareMenu:()=>{},stopPullDownRefresh:()=>{},
    env:{USER_DATA_PATH:'/test-only'},getFileSystemManager:()=>({writeFile:options=>calls.push(['file',options])})};
  for(const key of Object.keys(require.cache))if(key.includes(path.join('legacy','miniprogram','services')))delete require.cache[key];
  return {storage,requests,calls,modals};
}
function loadPage(name,options={}){
  let definition;global.Page=value=>{definition=value;};
  const filename=path.resolve(__dirname,'../legacy/miniprogram/pages/'+name+'/index.js');delete require.cache[filename];require(filename);
  const page={...definition,data:JSON.parse(JSON.stringify(definition.data)),setData(values){
    for(const [key,value]of Object.entries(values)){
      const parts=key.replace(/\[(\d+)\]/g,'.$1').split('.');let target=this.data;
      for(const part of parts.slice(0,-1)){if(target[part]===undefined)target[part]={};target=target[part];}target[parts[parts.length-1]]=value;
    }
  }};
  if(page.onLoad)page.onLoad(options);return page;
}
module.exports={fixture,loadPage};
