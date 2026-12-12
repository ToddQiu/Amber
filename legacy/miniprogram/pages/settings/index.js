const api = require('../../services/api');
const favorites = require('../../services/favorites');
const config = require('../../config');
const files = require('../../services/files');
const workspace = require('../../services/workspace');
const nav = require('../../services/navigation');
const diagnostics = require('../../services/diagnostics');

Page({
  data: {configured: false, count: 0, version: config.version, direct: config.dataMode === 'direct',sources:[],checks:[],checking:false,error:'',summary:''},
  onShow() { this.active=true;this.setData({configured: api.configured(), count: favorites.read().length});this.connectionState();
    if(diagnostics.state().checking)diagnostics.check().then(()=>this.connectionState(),()=>this.connectionState()); },
  onHide(){this.active=false;},
  onUnload(){this.active=false;},
  connectionState(){
    if(!this.active)return;
    const state=diagnostics.state(),format=row=>({...row,time:require('../../services/presentation').dateTime(row.time)});
    const done=state.rows.filter(row=>['ok','error'].includes(row.phase)).length,ok=state.rows.filter(row=>row.phase==='ok').length;
    this.setData({checking:state.checking,checks:state.rows.map(format),sources:api.sourceStatus().map(format),
      summary:state.rows.length?'已检查 '+done+'/'+state.rows.length+' · 有效 '+ok+' · 未通过 '+(done-ok):''});
  },
  async checkConnection(){if(this.data.checking)return;this.setData({checking:true,error:''});
    try{if(this.data.direct)await diagnostics.check(()=>this.connectionState());else{const result=await api.snapshot('market');if(this.active)this.setData({error:result.warning||''});}}
    catch(error){if(this.active)this.setData({error:error.message});}
    finally{this.connectionState();}},
  backup() { wx.showModal({title:'导出当前组合备份？',content:'仅包含当前组合的持仓、本金和私人研究；其他组合请分别导出。只生成本地文件，不要分享给无关人员。',success:result=>{if(result.confirm)files.exportFile('signal-private-backup.json',workspace.exportData());}}); },
  restore() { files.choose(['json'],content=>{const value=workspace.parseBackup(content);wx.showModal({title:'恢复个人备份？',
    content:value.positions.length+' 个仓位，'+value.cards.length+' 个研究版本。将替换当前组合的本机记录、提醒设置与关注；其他组合及电脑数据不变。建议先导出当前备份。',confirmText:'恢复',success:result=>{
      if(!result.confirm)return;try{workspace.restoreBackup(content);this.onShow();wx.showToast({title:'备份已恢复',icon:'none'});}catch(error){wx.showModal({title:'恢复失败，原数据保留',content:error.message,showCancel:false});}
    }});}); },
  capabilities() { nav.go('/pages/monitor/index?tab=social'); },
  clear() {
    try {
      api.clearMemory();
      ['overview', 'portfolio', 'market', 'research'].forEach(view => wx.removeStorageSync('signal.filters.' + view));
      wx.removeStorageSync('signal.research.preferences');wx.removeStorageSync('signal.quotes.v1');wx.removeStorageSync('signal.charts.v1');
      for(const key of ['signal.portfolio.preferences','signal.monitor.preferences','signal.chart.preferences'])wx.removeStorageSync(key);
      wx.showToast({title: '公开缓存与筛选已清除', icon: 'none'});
      this.onShow();
    } catch (_) { wx.showToast({title: '清除失败，请稍后重试', icon: 'none'}); }
  },
  clearFavorites() {
    wx.showModal({title: '清空我的关注？', content: '只删除这台设备上的关注列表，不影响桌面持仓。', confirmText: '清空', confirmColor: '#b9384c',
      success: result => {
        if (!result.confirm) return;
        try { favorites.clear(); this.setData({count: 0}); }
        catch (_) { wx.showToast({title: '清空失败，请稍后重试', icon: 'none'}); }
      }
    });
  }
});
