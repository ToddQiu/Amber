App({onLaunch() {
  const update = wx.getUpdateManager();
  update.onUpdateReady(() => wx.showModal({title:'STock 更新已就绪', content:'重新打开以使用新版云端工作台。',
    success: result => {if (result.confirm) update.applyUpdate();}}));
}});
