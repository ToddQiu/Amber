// Browser layout proxy only; this is not a WeChat compiler or device test.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const {present} = require('../miniprogram/services/presentation');
const {fixture,loadPage}=require('./mini_harness.cjs');
const root = path.resolve(__dirname, '..');
const mini = path.join(root, 'miniprogram');
const out = path.join(root, 'docs/wechat-release/qa-mobile');
const now = new Date().toISOString();
const raw = {data_as_of: now, data: {
  freshness: {news_collected_at: now}, stats: {news_count: 3, bullish: 1, bearish: 1},
  news: [{title: '[合成测试数据] 成本改善仍需观察；竞争加剧可能抵消部分收益', market: 'US', symbol: 'MS', stance: 'neutral',
    source: '合成测试来源', published_at: now, url: 'https://example.com/test-only', impact_reason: '事实与推断分开；没有预期基准，不判定超预期。'},
    {title: '[合成测试数据] ' + '长中文标题用于检验换行与布局。'.repeat(18), market: 'US', symbol: 'SCO', stance: 'unknown', published_at: now}],
  movements: [{market: 'HK', symbol: '830', name: '[合成数据] 很长的港股中文公司名称布局检验', change_pct: -2, reason: '原因待确认'}],
  summary: {total_market_value_cny: 1234567.89, principal_cny: 1300000, total_pnl_cny: -65432.11, principal_loss_pct: 5.03,
    valuation_complete: false, position_count: 2, valued_count: 1, stale_valued_count: 1, daily_pnl_count: 0},
  positions: [{name: '[合成数据] 摩根士丹利', market: 'US', symbol: 'MS', quantity: 10, price: 0, market_value_cny: 0,
    pnl_cny: -12.5, pnl_pct: -1, currency: 'USD', quote_status: 'stale', quote_time: now, quote_source: '合成测试来源'},
    {name: '[合成数据] MissingQuote'.repeat(5), symbol: 'UNKNOWN', currency: 'USD', quote_status: 'waiting', quantity: 0}],
  assets: ['GOLD', 'BTC', 'OIL', 'US5Y'].map((key, index) => ({key, name: ['黄金', 'Bitcoin', 'WTI 原油', '五年期美债收益率'][index],
    price: index === 3 ? 3.567 : 123456.78, quote_status: index > 1 ? 'delayed' : 'live', price_time: now,
    unit: index === 3 ? '年化收益率 %' : 'USD', change_24h: -0.3, change_bps: 2.5, source: '合成测试来源',
    quote_note: index === 3 ? '收益率不是债券价格。' : ''})),
  items: [{id: 'test-only', name: '[合成数据] 摩根士丹利研究', market: 'US', symbol: 'MS', target: 'US:MS', stance: 'neutral',
    assessment_status: 'insufficient', data_as_of: '2026-10-08', facts: '合成测试事实，不代表真实财报。', fundamentals: '基本面待验证。',
    valuation: '未取得完整估值基准。', risks: '合成风险条目。', scenarios: {bullish: {thesis: '经营改善情景', conditions: '利润率改善', invalidation: '利润率恶化'}},
    evidence: [{url: 'https://example.com/test-only', role: 'counter', excerpt: '合成反证，不用于真实研究。'}]}], total: 1
}};
const syntheticNews=require('../miniprogram/services/news').analyze({title:'[合成测试] 苹果营收增长，而微软营收下滑',
  summary:'[合成测试] 苹果营收增长。微软营收下滑。',source:'[合成测试] 非真实新闻',published_at:now,collected_at:now,
  url:'https://finance.sina.com.cn/synthetic-layout.shtml',topics:[]},require('../miniprogram/services/presentation').catalog({includeCustom:false}));
raw.data.news.push(syntheticNews);

async function render(page, view, width, variant = 'loaded', height = 844) {
  await page.setViewportSize({width, height});
  const native=['research','portfolio','settings','detail','editor','monitor','chart'].includes(view);
  const template = fs.readFileSync(path.join(mini, native ? 'pages/'+view+'/index.wxml' : 'components/workbench/index.wxml'), 'utf8');
  const styles = fs.readFileSync(path.join(mini, 'app.wxss'), 'utf8')+fs.readFileSync(path.join(mini,'surface.wxss'),'utf8') + fs.readFileSync(path.join(mini, native ? 'pages/'+view+'/index.wxss' : 'components/workbench/index.wxss'), 'utf8').replace(/@import[^;]+;/g,'');
  await page.goto('https://mini-ui.invalid/test');
  const empty = variant === 'empty';
  const query = variant === 'no-match' ? 'No matching company 999999' : '';
  const model = present(view, empty ? null : raw, {expandedId: 'test-only', query,
    favorites: empty ? [] : ['US:MS', 'ASSET:US5Y', 'COMPANY:microsoft']});
  let state = {view, title: {overview: '总览', portfolio: '我的资产', market: '市场监测', research: '研究复盘'}[view], model,
    loading: false, error: variant === 'error' ? '公开数据暂时不可用，请稍后重试' : '', connected: !empty, query, stanceIndex: 0, sortIndex: 0,
    stances: ['全部判断', '看多', '中性', '看空'], sorts: ['最近关注', '名称排序'],
    configured: true, direct: true, count: 3, version: '0.4.0-research'};
  const drawCommands=[];
  if(native){
    const {storage}=fixture(),w=require('../miniprogram/services/workspace');
    if(!empty){w.savePosition({name:'[合成测试] 超长中文公司名字'.repeat(5),market:'US',symbol:'MSFT',currency:'USD',quantity:10,cost:100,manual_price:90,price_date:'2026-10-10'});
      w.saveCard({name:'[合成测试] 研究样本',target:'US:MSFT',kind:'stock',stance:'neutral',facts:'测试事实，不代表真实财报。',scenarios:{},evidence:[]});
      storage.set('signal.favorites.v1',['COMPANY:microsoft']);}
    require('../miniprogram/services/news').remember([syntheticNews]);
    const newsId=require('../miniprogram/services/identifiers').newsId(syntheticNews);
    const options=view==='detail'?variant==='news'?{kind:'news',id:newsId}:variant==='news_analysis'?{kind:'news_analysis',id:newsId+'@US:MSFT'}:
      variant==='sentiment'?{kind:'sentiment',id:'US:MSFT'}:{kind:'company',id:'microsoft'}:view==='editor'?{kind:'card'}:view==='monitor'?{tab:variant==='loaded'?'feed':variant}:view==='chart'?{target:'ASSET:BTC'}:{};
    const instance=loadPage(view,options);if(instance.onShow)instance.onShow();
    if(view==='editor'&&variant.startsWith('group-'))instance.changeGroup({detail:{value:Number(variant.slice(6))}});
    if(view==='research'&&variant!=='loaded'&&variant!=='no-match')instance.tabChange({currentTarget:{dataset:{key:variant}}});
    if(view==='research'&&variant==='no-match')instance.queryChange({detail:{value:'No matching company 999999'}});
    state={...state,...instance.data};
    if(view==='settings'&&variant==='diagnostics')state={...state,summary:'已检查 9/9 · 有效 0 · 未通过 9',checks:require('../miniprogram/services/direct').DOMAINS.map(host=>({host,label:'[合成测试] 来源',phase:'error',status:'请求失败',time:now,detail:'微信尚未允许该来源的 request 域名：'+host}))};
    if(instance.onHide)instance.onHide();
    if(view==='chart'){
      const points=Array.from({length:60},(_,index)=>({time:new Date(Date.UTC(2026,9,1,0,index)).toISOString(),open:100+index*0.1,close:100+index*0.1+Math.sin(index)*0.5,high:101+index*0.1,low:99+index*0.1}));
      wx.createCanvasContext=()=>Object.fromEntries(['setFillStyle','fillRect','setStrokeStyle','setLineWidth','beginPath','moveTo','lineTo','stroke','draw'].map(key=>[key,(...args)=>drawCommands.push([key,args])]));
      wx.createSelectorQuery=()=>{let callback;const query={in:()=>query,select:()=>query,boundingClientRect:value=>{callback=value;return query;},exec:()=>callback({width:Math.min(width,760)-32})};return query;};
      instance.ready=true;instance.result={points,lineOnly:false};instance.setData({mode:variant==='loaded'?'daily':variant});instance.draw();instance.inspect({detail:{x:width/2}});
      state={...state,...instance.data,error:'',hasChart:true,source:'[合成测试] 图形检查，不是真实报价',indicators:require('../miniprogram/services/technical').analyze(points).map(row=>({...row,value:String(row.value)}))};
    }
  }
  await page.evaluate(({template, styles, state}) => {
    const evaluate = (value, context) => value.replace(/{{([\s\S]*?)}}/g, (_, expression) => {
      const result = Function('ctx', `with(ctx){return (${expression});}`)(context);
      return result === undefined || result === null ? '' : String(result);
    });
    const expression = (value, context) => {
      if (!value.startsWith('{{')) return value;
      return Function('ctx', `with(ctx){return (${value.slice(2, -2)});}`)(context);
    };
    const xml = new DOMParser().parseFromString('<root xmlns:wx="urn:wechat">' + template.replace(/wx:else(?=[\s>])/g, 'wx:else=""').replace(/&(?![a-z]+;|#\d+;)/g, '&amp;').replace(/{{[\s\S]*?}}/g,value=>value.replace(/</g,'&lt;')) + '</root>', 'text/xml');
    if (xml.querySelector('parsererror')) throw new Error(xml.querySelector('parsererror').textContent);
    function children(parent, context, destination) {
      let matched = false;
      for (const node of parent.childNodes) {
        if (node.nodeType !== Node.ELEMENT_NODE) { if (node.nodeType === Node.TEXT_NODE) destination.append(document.createTextNode(evaluate(node.textContent, context))); continue; }
        if (node.hasAttribute('wx:if')) { matched = Boolean(expression(node.getAttribute('wx:if'), context)); if (!matched) continue; }
        else if(node.hasAttribute('wx:elif')) {if(matched)continue;matched=Boolean(expression(node.getAttribute('wx:elif'),context));if(!matched)continue;}
        else if (node.hasAttribute('wx:else')) { if (matched) continue; }
        else matched = false;
        const list = node.hasAttribute('wx:for') ? expression(node.getAttribute('wx:for'), context) || [] : [null];
        list.forEach((item, index) => {
          const local = node.hasAttribute('wx:for') ? {...context, [node.getAttribute('wx:for-item') || 'item']: item, index} : context;
          const tag = {view: 'div', text: 'span', image: 'img', block: 'div', picker: 'div', 'scroll-view':'div', 'checkbox-group': 'div', checkbox: 'input', slider:'input'}[node.tagName] || node.tagName;
          const output = document.createElement(tag);
          if (node.tagName === 'block') output.style.display = 'contents';
          if (node.tagName === 'checkbox') output.type = 'checkbox';
          if (node.tagName === 'slider') output.type = 'range';
          for (const attribute of node.attributes) {
            if (attribute.name.startsWith('wx:') || attribute.name.startsWith('bind')) continue;
            if (['disabled','checked','hidden'].includes(attribute.name)) output[attribute.name] = Boolean(expression(attribute.value, local));
            else output.setAttribute(attribute.name, evaluate(attribute.value, local));
          }
          children(node, local, output);
          destination.append(output);
        });
      }
    }
    document.head.innerHTML = '<meta name="viewport" content="width=device-width,initial-scale=1">';
    const style = document.createElement('style');
    style.textContent = styles.replace(/\bpage\s*{/g, 'body {').replace(/(?<![.\w-])image\b/g,'img').replace(/(?<![.\w-])view\b/g,'div').replace(/(?<![.\w-])picker\b/g,'div') + 'body{margin:0;padding:28px 0 82px}button{border:0;min-height:44px;cursor:pointer}input,textarea{font:inherit}img{object-fit:contain}*{box-sizing:border-box}[scroll-x="true"]{display:block;width:100%;overflow-x:auto}.fixture-label{position:fixed;top:0;left:0;right:0;background:#fff4e0;color:#795006;font:11px sans-serif;text-align:center;z-index:4;height:24px}.native-tabs{position:fixed;bottom:0;left:0;right:0;display:flex;background:white;border-top:1px solid #e0e4eb;padding:12px 4px;z-index:4}.native-tab{flex:1;text-align:center;font-size:11px;color:#616977}.native-tab img{display:block;width:22px;height:22px;margin:0 auto 4px}button:focus-visible,input:focus-visible{outline:2px solid #285bb1;outline-offset:2px}';
    document.head.append(style);
    document.body.innerHTML = '<div class="fixture-label">浏览器布局代理 · 合成测试数据 · 非微信真机</div>';
    children(xml.documentElement, state, document.body);
    const tabs = document.createElement('div'); tabs.className = 'native-tabs';
    [['overview','总览'],['portfolio','我的资产'],['market','市场'],['research','研究'],['settings','设置']].forEach(([key,label]) => {
      const tab = document.createElement('div'); tab.className = 'native-tab';
      tab.innerHTML = `<img src="/static/${key}-${key === state.view ? 'selected' : 'default'}.png">${label}`; tabs.append(tab);
    });
    if(['overview','portfolio','market','research','settings'].includes(state.view))document.body.append(tabs);
  }, {template, styles, state});
  if(drawCommands.length){
    const pixels=await page.evaluate(commands=>{const canvas=document.querySelector('canvas');canvas.width=Math.round(canvas.getBoundingClientRect().width);canvas.height=240;
      const context=canvas.getContext('2d');for(const [key,args]of commands){const properties={setFillStyle:'fillStyle',setStrokeStyle:'strokeStyle',setLineWidth:'lineWidth'};
        if(properties[key])context[properties[key]]=args[0];else if(key!=='draw')context[key](...args);}
      const image=context.getImageData(0,0,canvas.width,canvas.height);let colored=0;for(let i=0;i<image.data.length;i+=4)if(image.data[i]<180||image.data[i+1]<180||image.data[i+2]<180)colored++;
      return colored;},drawCommands);
    assert.ok(pixels>100,'Chart canvas must contain visible series, not only a blank background');
  }
  await page.evaluate(() => Promise.all(Array.from(document.images).map(img => img.complete ? Promise.resolve() : new Promise(resolve => {img.onload = img.onerror = resolve;}))));
  const result = await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth > innerWidth,
    brokenImages: [...document.images].filter(img => !img.naturalWidth).map(img => img.src),
    wideElements: [...document.querySelectorAll('button,input,img,textarea')].filter(element => {if(element.closest('[scroll-x="true"]')||!element.getClientRects().length)return false;const r=element.getBoundingClientRect(); return r.left < -1 || r.right > innerWidth + 1;}).map(element => element.className),
    undersizedButtons: [...document.querySelectorAll('button')].filter(element=>{const r=element.getBoundingClientRect();return r.width>0&&r.height>0&&(r.width<43||r.height<43);}).map(element=>element.className),
    editorFooter: (()=>{const footer=document.querySelector('.editor-actions');if(!footer)return null;const r=footer.getBoundingClientRect();return {top:r.top,bottom:r.bottom};})()
  }));
  const filename = `${view}-${variant}-${width}x${height}.png`;
  await page.screenshot({path: path.join(out, filename), fullPage: true});
  if(['detail','editor','chart'].includes(view)||view==='research'&&variant==='etf')await page.screenshot({path:path.join(out,`${view}-${variant}-${width}x${height}-viewport.png`)});
  assert.equal(result.overflow, false, `${view}/${width}: horizontal overflow ${JSON.stringify(result.wideElements)}`);
  assert.deepEqual(result.brokenImages, [], `${view}/${width}: missing PNG`);
  assert.deepEqual(result.wideElements, [], `${view}/${width}: controls overflow`);
  assert.deepEqual(result.undersizedButtons, [], `${view}/${width}: undersized tap targets`);
  if(result.editorFooter){assert.ok(result.editorFooter.top>=0&&result.editorFooter.bottom<=height+1,'Save remains within the viewport');}
  return {view, width, height, variant, ...result, screenshot: filename};
}

(async () => {
  fs.mkdirSync(out, {recursive: true});
  const browser = await chromium.launch({channel:'msedge', headless:true});
  const results = [];
  try {
    const page = await browser.newPage();
    await page.route('https://mini-ui.invalid/**', route => {
      const pathname = new URL(route.request().url()).pathname;
      if (pathname.startsWith('/static/') && /^[a-z0-9-]+\.png$/.test(path.basename(pathname))) {
        return route.fulfill({contentType:'image/png', body:fs.readFileSync(path.join(mini, pathname.slice(1)))});
      }
      return route.fulfill({contentType:'text/html', body:'<!doctype html><html><head></head><body></body></html>'});
    });
    for (const [width,height] of [[320,568],[375,667],[390,844],[430,932],[844,390],[768,1024],[1024,768]]){
      for (const view of ['overview','portfolio','market','research','settings','detail','editor','monitor','chart']) results.push(await render(page, view, width,'loaded',height));
      results.push(await render(page,'settings',width,'diagnostics',height));
    }
    for (const [view, width, variant] of [['overview',390,'empty'], ['market',320,'empty'], ['portfolio',320,'empty'],
      ['research',320,'no-match'], ['overview',320,'error']]) results.push(await render(page, view, width, variant));
    for(const width of [320,430]){
      for(const tab of ['etf','landscape','earnings','forecasts','inputs','stats'])results.push(await render(page,'research',width,tab));
      for(const view of ['detail','editor','monitor'])results.push(await render(page,view,width));
      for(const mode of ['daily','weekly','intraday'])results.push(await render(page,'chart',width,mode));
      for(const tab of ['korea','social','alerts','watchlist','funds','movements','sentiment'])results.push(await render(page,'monitor',width,tab));
      for(const kind of ['news','news_analysis','sentiment'])results.push(await render(page,'detail',width,kind));
      for(const group of [1,2,3,4,5])results.push(await render(page,'editor',width,'group-'+group));
    }
    fs.writeFileSync(path.join(out, 'layout-report.json'), JSON.stringify({scope:'Browser proxy; NOT WeChat runtime/device acceptance', results}, null, 2));
    console.log(`Passed ${results.length} browser layout proxy cases; WeChat compile/device validation remains pending.`);
  } finally { await browser.close(); }
})().catch(error => {console.error(error.stack);process.exitCode=1;});
