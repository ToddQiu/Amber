const api = require('./services/api');

App({
  onLaunch() {
    const update = wx.getUpdateManager();
    update.onUpdateReady(() => wx.showModal({
      title: '新版本已准备好', content: '重新打开以更新 STock。',
      success: result => { if (result.confirm) update.applyUpdate(); }
    }));
  },
  onHide() {
    api.suspend();
    getCurrentPages().forEach(page => { if (page.suspend) page.suspend(); });
  }
});
