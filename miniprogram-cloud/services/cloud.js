const config = require('../config');
const KEY = 'stock.cloud.session.v1';
let session = null, epoch = 0, selected = null;
function read() {
  if (!session) {
    const saved = wx.getStorageSync(KEY);
    if (saved && saved.origin === config.apiBase && /^mini_[A-Za-z0-9_-]{43}$/.test(saved.token || '')) session = saved;
  }
  return session;
}
function clear() {epoch++; session = null; selected = null; wx.removeStorageSync(KEY);}
function install(value) {session = {...value, origin: config.apiBase}; wx.setStorageSync(KEY, session);}
function currentEpoch() {return epoch;}
function choose(book) {selected = book;}
function book() {return selected;}
function headers(scope, authenticated = true) {
  const s = read();
  const result = {'Content-Type':'application/json'};
  if (authenticated && s) Object.assign(result, {Authorization:'Bearer '+s.token, 'X-STock-Workspace':s.user, 'X-STock-Group':s.group});
  if (scope && scope.shared) {
    result['X-STock-Shared-Book'] = scope.id;
    if (scope.owner_workspace) result['X-STock-Book-Workspace'] = scope.owner_workspace;
  }
  return result;
}
function request(path, {method='GET', data, scope, authenticated=true} = {}) {
  if (!/^\/api\/[A-Za-z0-9/_?.=&%:-]+$/.test(path)) return Promise.reject(new Error('接口路径无效'));
  if (authenticated && !read()) return Promise.reject(Object.assign(new Error('请先登录 Amber'), {status:401}));
  const generation = epoch;
  return new Promise((resolve,reject) => wx.request({url:config.apiBase+path,method,data,header:headers(scope,authenticated),timeout:20000,
    success(response) {
      if (generation !== epoch) return reject(Object.assign(new Error('账号已切换'), {stale:true}));
      if (response.statusCode < 200 || response.statusCode >= 300) {
        if (response.statusCode === 401 && authenticated) clear();
        return reject(Object.assign(new Error(response.data && response.data.error || '云端请求未完成（'+response.statusCode+'）'), {status:response.statusCode}));
      }
      resolve(response.data);
    }, fail(error) {
      reject(new Error(/not in domain|不在.*域名/.test(error.errMsg || '') ? '微信后台尚未允许 Amber 服务域名' : '网络未连接。数据未同步，请稍后重试。'));
    }}));
}
async function login(name,password) {
  clear();
  const result = await request('/api/mini/session', {method:'POST',data:{name,password},authenticated:false});
  install(result); return result;
}
async function identify() {
  const prior=read();
  if (!prior) throw Object.assign(new Error('请先登录 Amber'), {status:401});
  // Session endpoint resolves the current group; stale group headers are not used there.
  const result = await request('/api/mini/session');
  if (prior.user !== result.user || prior.group !== result.group) {epoch++; selected=null;}
  install({...result,token:prior.token});return result;
}
async function logout() {try {await request('/api/mini/session',{method:'POST',data:{action:'logout'}});} finally {clear();}}
async function password(current,next) {
  const result=await request('/api/mini/session',{method:'POST',data:{action:'password',current,new:next}});
  clear();install(result);
}
function downloadReport(id) {
  const generation=epoch;
  return new Promise((resolve,reject)=>wx.downloadFile({url:config.apiBase+'/api/briefings/pdf?id='+encodeURIComponent(id),header:headers(),timeout:60000,
    success(response) {
      if (generation!==epoch || response.statusCode!==200) return reject(new Error('PDF 未准备好或登录已失效，请刷新报告后重试'));
      wx.openDocument({filePath:response.tempFilePath,fileType:'pdf',showMenu:true,success:resolve,fail:()=>reject(new Error('PDF 已下载，但微信未能打开'))});
    },fail:()=>reject(new Error('PDF 下载失败，请检查微信 downloadFile 域名配置'))}));
}
module.exports={read,clear,currentEpoch,choose,book,request,login,identify,logout,password,downloadReport};
