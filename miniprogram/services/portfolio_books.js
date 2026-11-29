const KEY='stock.portfolio.books.v1', SELECTED='stock.portfolio.selected';
function list(){const rows=wx.getStorageSync(KEY);if(!rows)return [{id:'default',name:'默认组合'}];
  if(!Array.isArray(rows)||!rows.length||rows.length>100||!rows.some(r=>r.id==='default')||rows.some(r=>!r||!validId(r.id)||typeof r.name!=='string'))throw new Error('组合目录异常，请保留本机数据');return rows;}
function validId(id){return id==='default'||typeof id==='string'&&/^p-[a-z0-9-]{10,60}$/.test(id);}
function selected(){const id=wx.getStorageSync(SELECTED)||'default';return list().some(r=>r.id===id)?id:'default';}
function select(id){if(!list().some(r=>r.id===id))throw new Error('组合不存在');wx.setStorageSync(SELECTED,id);}
function key(base,id=selected()){if(!validId(id)||!list().some(r=>r.id===id))throw new Error('组合不存在');return id==='default'?base:base+'.portfolio.'+id;}
function save(name,id){if(typeof name!=='string'||!name.trim()||name.trim().length>60||/[\u0000-\u001f]/.test(name))throw new Error('组合名称须为1至60个字符');
  name=name.trim();const rows=list();if(rows.some(r=>r.id!==id&&r.name.toLowerCase()===name.toLowerCase()))throw new Error('组合名称已存在');
  let row;if(id){row=rows.find(r=>r.id===id);if(!row)throw new Error('组合不存在');row.name=name;}else{if(rows.length>=100)throw new Error('最多100个组合');row={id:'p-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,12),name};rows.push(row);}
  wx.setStorageSync(KEY,rows);return row;}
function remove(id){if(id==='default')throw new Error('默认组合可改名，不能删除');const rows=list();if(!rows.some(r=>r.id===id))throw new Error('组合不存在');
  const value=require('./workspace').read(id);if(value.positions.length||value.account.principal||value.account.cash||value.cards.length||value.inputs.length)throw new Error('组合仍有持仓、资金或研究记录，不能删除');
  const plans=wx.getStorageSync(key('stock.investment.plans.v1',id));if(plans?.length)throw new Error('组合仍有配置计划，不能删除');
  wx.setStorageSync(KEY,rows.filter(r=>r.id!==id));if(wx.getStorageSync(SELECTED)===id)wx.setStorageSync(SELECTED,'default');}
module.exports={list,selected,select,key,save,remove};
