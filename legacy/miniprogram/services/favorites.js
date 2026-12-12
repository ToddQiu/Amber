const KEY = 'signal.favorites.v1';
const w = require('./workspace');
const {target} = require('./validation');

function read() {
  const value = w.read(), stored = value.favorites === undefined ? wx.getStorageSync(KEY) : value.favorites;
  return Array.isArray(stored) ? [...new Set(stored.filter(key => target(key)))].slice(0, 100) : [];
}

function toggle(key) {
  if (!target(key)) throw new Error('标的代码格式无效');
  const current = read();
  const next = current.includes(key) ? current.filter(item => item !== key) : [...current, key];
  if(next.length>100)throw new Error('最多关注 100 个标的');
  w.change(value=>{value.favorites=next;});
  return next;
}

function clear() { w.change(value=>{value.favorites=[];}); }
module.exports = {read, toggle, clear};
