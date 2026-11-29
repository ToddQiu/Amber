const nav=require('../../services/navigation');
Component({
  properties: {view: String, title: String, model: Object, loading: Boolean, error: String, connected: Boolean,
    query: String, stanceIndex: Number, sortIndex: Number},
  data: {stances: ['全部判断', '看多', '中性', '看空'], sorts: ['最近关注', '名称排序']},
  methods: {
    refresh() { this.triggerEvent('refresh'); },
    queryChange(event) { this.triggerEvent('filter', {query: event.detail.value.slice(0, 100)}); },
    stanceChange(event) { this.triggerEvent('filter', {stanceIndex: Number(event.detail.value)}); },
    sortChange(event) { this.triggerEvent('filter', {sortIndex: Number(event.detail.value)}); },
    expand(event) { this.triggerEvent('expand', {id: event.currentTarget.dataset.id}); },
    favorite(event) { this.triggerEvent('favorite', {key: event.currentTarget.dataset.key}); },
    research() { wx.switchTab({url: '/pages/research/index'}); },
    news(event) { nav.detail('news',event.currentTarget.dataset.id); },
    sentiment(event) { nav.detail('sentiment',event.currentTarget.dataset.id); },
    asset(event) { nav.detail('asset',event.currentTarget.dataset.key); },
    monitor(event) { nav.go('/pages/monitor/index?tab='+event.currentTarget.dataset.tab); },
    instrument(event) { nav.detail('instrument',event.currentTarget.dataset.key); },
    settings() { wx.switchTab({url: '/pages/settings/index'}); },
    copySource(event) {
      const url = event.currentTarget.dataset.url;
      if (/^https?:\/\//i.test(url || '')) wx.setClipboardData({data: url,
        fail: () => wx.showToast({title: '复制失败，请稍后重试', icon: 'none'})});
    }
  }
});
