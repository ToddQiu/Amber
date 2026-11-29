const api = require('./api');
const favorites = require('./favorites');
const {present} = require('./presentation');
const config = require('../config');

function createPage(view, title) {
  return {
    data: {view, title, model: {}, loading: false, error: '', connected: false, query: '', stanceIndex: 0, sortIndex: 0},
    onLoad() {
      const preferences = wx.getStorageSync('signal.filters.' + view) || {};
      this.setData({query: typeof preferences.query === 'string' ? preferences.query.slice(0, 100) : '',
        stanceIndex: [0, 1, 2, 3].includes(preferences.stanceIndex) ? preferences.stanceIndex : 0,
        sortIndex: [0, 1].includes(preferences.sortIndex) ? preferences.sortIndex : 0});
    },
    onShow() {
      this.visible = true;
      if (wx.showShareMenu) wx.showShareMenu({menus: ['shareAppMessage', 'shareTimeline']});
      this.snapshot = api.cached(view);
      this.setData({connected: api.configured(), error: ''});
      this.render();
      this.read();
      clearInterval(this.timer);
      if (view !== 'portfolio' && api.configured()) this.timer = setInterval(() => this.read(), config.foregroundRefreshMs);
    },
    suspend() {
      this.visible = false;
      this.readId = (this.readId || 0) + 1;
      clearInterval(this.timer);
      this.setData({loading: false});
    },
    onHide() { this.suspend(); },
    onUnload() { this.suspend(); },
    async onPullDownRefresh() { try { await this.read(); } finally { wx.stopPullDownRefresh(); } },
    async read() {
      if (this.data.loading || !this.visible) return;
      if (view === 'portfolio' || !api.configured()) { this.render(); return; }
      const readId = this.readId = (this.readId || 0) + 1;
      this.setData({loading: true, error: ''});
      try {
        const result = await api.snapshot(view);
        if (!this.visible || this.readId !== readId) return;
        this.snapshot = result;
        if(view==='market'){
          try{require('./workspace').advance(result.data.assets);require('./alerts').observe(result.data.assets);}
          catch(error){wx.showToast({title:'本地监测记录未保存：'+error.message,icon:'none'});}
        }
        this.render();
        this.setData({error: result.warning || ''});
      } catch (error) {
        if (this.visible && this.readId === readId) this.setData({error: error.message});
      } finally {
        if (this.visible && this.readId === readId) this.setData({loading: false});
      }
    },
    render() {
      this.setData({model: present(view, this.snapshot, {query: this.data.query,
        stance: ['all', 'bullish', 'neutral', 'bearish'][this.data.stanceIndex], sort: this.data.sortIndex,
        expandedId: this.expandedId, favorites: favorites.read()})});
    },
    filter(event) {
      const input = event.detail;
      const values = {};
      if (typeof input.query === 'string') values.query = input.query.slice(0, 100);
      if ([0, 1, 2, 3].includes(input.stanceIndex)) values.stanceIndex = input.stanceIndex;
      if ([0, 1].includes(input.sortIndex)) values.sortIndex = input.sortIndex;
      this.setData(values);
      wx.setStorageSync('signal.filters.' + view, {query: this.data.query, stanceIndex: this.data.stanceIndex, sortIndex: this.data.sortIndex});
      this.render();
    },
    favorite(event) {
      try { favorites.toggle(event.detail.key); this.render(); }
      catch (_) { wx.showToast({title: '关注未保存，请稍后重试', icon: 'none'}); }
    },
    expand(event) { this.expandedId = this.expandedId === event.detail.id ? '' : event.detail.id; this.render(); },
    onShareAppMessage() { return {title: 'STock · 公司与市场研究', path: '/pages/' + view + '/index'}; },
    onShareTimeline() { return {title: 'STock · 公司与市场研究'}; }
  };
}

module.exports = createPage;
