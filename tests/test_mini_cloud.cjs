const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '../miniprogram-cloud');
const token = 'mini_' + 'a'.repeat(43);
const identity = {token,user:'member-one',display_name:'Harry',group:'1',workspace_name:'MH 共用工作台'};

function setup() {
  for (const filename of Object.keys(require.cache)) if (filename.startsWith(root)) delete require.cache[filename];
  const storage = {}, requests = [], navigation = [];
  const state = {respond:()=>({statusCode:200,data:{ok:true}})};
  global.wx = {
    getStorageSync:k=>storage[k],setStorageSync:(k,v)=>{storage[k]=structuredClone(v);},removeStorageSync:k=>{delete storage[k];},
    request(options) {requests.push(options);const reply=state.respond(options);if(reply)queueMicrotask(()=>options.success(reply));},
    showModal:o=>o.success({confirm:true}),showToast(){},switchTab:o=>navigation.push(o.url),reLaunch:o=>navigation.push(o.url),stopPullDownRefresh(){}
  };
  const cloud=require(root+'/services/cloud');
  const createPage=require(root+'/services/page').createPage;
  const p=require(root+'/services/present');
  function page(view) {
    const result=createPage(view); result.data=structuredClone(result.data);result.active=true;result.requestId=0;
    result.setData=values=>{for(const [k,v] of Object.entries(values)){
      const parts=k.replace(/\[(\d+)\]/g,'.$1').split('.');let dest=result.data;
      for(const part of parts.slice(0,-1))dest=dest[part];dest[parts.at(-1)]=v;
    }};
    return result;
  }
  async function login(info=identity) {state.respond=()=>({statusCode:200,data:info});await cloud.login('Harry','secret-test-password');}
  return {cloud,page,p,storage,requests,navigation,state,login};
}

test('native token storage excludes password; workspace and shared-book headers stay scoped',async()=>{
  const h=setup();await h.login();
  assert.equal(JSON.stringify(h.storage).includes('secret-test-password'),false);
  h.state.respond=()=>({statusCode:200,data:{portfolios:[]}});
  await h.cloud.request('/api/portfolios',{scope:{id:'book1',shared:true,owner_workspace:'group:1'}});
  const req=h.requests.at(-1);
  assert.equal(req.header.Authorization,'Bearer '+token);
  assert.equal(req.header['X-STock-Workspace'],'member-one');
  assert.equal(req.header['X-STock-Group'],'1');
  assert.equal(req.header['X-STock-Book-Workspace'],'group:1');
  assert.equal(req.header['X-STock-Shared-Book'],'book1');
  assert.equal(req.header.Referer,undefined);assert.equal(req.header.Cookie,undefined);
  await assert.rejects(h.cloud.request('https://foreign.example/api/data'),/接口路径/);
});

test('late response cannot repopulate data after another account logs in',async()=>{
  const h=setup();await h.login();h.state.respond=()=>null;
  const old=h.cloud.request('/api/portfolio/details');const request=h.requests.at(-1);
  await h.login({...identity,user:'guest',group:'personal',token:'mini_'+'b'.repeat(43)});
  request.success({statusCode:200,data:{private:'MH'}});
  await assert.rejects(old,error=>error.stale===true);
  assert.equal(h.cloud.read().user,'guest');
});

test('changed group clears every private page field before downstream request fails',async()=>{
  const h=setup();await h.login();const page=h.page('research');page.seenEpoch=h.cloud.currentEpoch();
  page.setData({whitelist:[{symbol:'PRIVATE'}],news:[{title:'PRIVATE'}],reports:[{id:'PRIVATE'}]});
  h.state.respond=o=>o.url.endsWith('/api/mini/session')?{statusCode:200,data:{...identity,group:'personal'}}:{statusCode:503,data:{error:'offline'}};
  await page.refresh();
  assert.deepEqual(page.data.whitelist,[]);assert.deepEqual(page.data.news,[]);assert.deepEqual(page.data.reports,[]);
  assert.equal(page.data.session.group,'personal');assert.equal(page.data.error,'offline');
});

test('account form uses original-currency principal and preserves other cash balances',async()=>{
  const h=setup();await h.login();const page=h.page('portfolio');const book={id:'wz',key:'own|wz',label:'温州实盘'};
  h.cloud.choose(book);page.data.selected=book;page.data.portfolio={base_currency:'CNY',account:{principal:123,principal_currency:'USD',cash_balances:{CNY:10,USD:20,HKD:30}}};
  page.editAccount();assert.match(page.data.form.fields[0].label,/USD/);
  page.data.form.fields.find(f=>f.key==='cash_CNY').value='15';page.refresh=async()=>{};
  await page.save();const payload=h.requests.at(-1).data;
  assert.equal(payload.principal_currency,'USD');assert.equal(payload.principal,'123');
  assert.deepEqual(payload.cash_balances,{CNY:'15',USD:'20',HKD:'30'});
  assert.equal(payload.principal_base,undefined);assert.equal(payload.cash_base,undefined);
});

test('trade retry reuses request id and does not fabricate a successful local adjustment',async()=>{
  const h=setup();await h.login();const page=h.page('portfolio'),book={id:'wz',key:'own|wz',label:'温州实盘'};
  h.cloud.choose(book);page.data.selected=book;page.allRows=[{key:'US:GS',name:'GS',market:'US',symbol:'GS',currency:'USD',quantity:10}];
  page.trade({currentTarget:{dataset:{key:'US:GS',action:'sell'}}});
  const values={quantity:'2',execution_price:'100',fee:'0',trade_date:'2026-11-28',extra_buy_fee:'0',sell_reason:'调整配置'};
  page.data.form.fields.forEach(f=>f.value=values[f.key]);page.data.form.confirmed=true;page.refresh=async()=>{};
  h.state.respond=()=>({statusCode:503,data:{error:'网络故障'}});await page.save();
  const first=h.requests.at(-1).data;assert.ok(page.data.form);assert.equal(page.allRows[0].quantity,10);
  h.state.respond=()=>({statusCode:200,data:{ok:true}});await page.save();
  const second=h.requests.at(-1).data;assert.deepEqual(second,first);assert.equal(second.cost_fees_confirmed,true);
  assert.equal(second.sell_reason,'调整配置');assert.equal(page.data.form,null);
});

test('portfolio ledger loads the separate details route; imported cost remains original currency',async()=>{
  const h=setup();await h.login();const page=h.page('portfolio'),book={id:'wz',key:'own|wz'};h.cloud.choose(book);page.data.selected=book;
  h.state.respond=()=>({statusCode:200,data:{portfolio_id:'wz',trades:{records:[{id:'sale',trade_type:'减仓',trade_date:'2026-11-28',quantity:0.25,execution_price:9,fee:0}],initial_positions:[{id:'initial',recorded_at:'2026-11-26',quantity:5900,average_cost:12,original_cost:10.1986,cost_currency:'CNY',currency:'HKD'}]}}});
  await page.toggleLedger();assert.match(h.requests.at(-1).url,/portfolio\/details\?portfolio_id=wz$/);
  assert.equal(page.data.trades[0].quantityText,'0.2500');assert.equal(page.data.trades[1].priceText,'10.1986');assert.equal(page.data.trades[1].currency,'CNY');
  assert.equal(page.data.trades[1].feeText,'—');
});

test('market uses quotes array, current ticks and basis points without turning missing into zero',async()=>{
  const h=setup();await h.login();const page=h.page('market');
  h.state.respond=o=>({statusCode:200,data:o.url.endsWith('/api/mini/session')?identity:o.url.endsWith('/api/assets')?{assets:[{key:'US5Y',price:4,change_bps:5.7},{key:'GOLD',price:null}],current_quotes:{US5Y:{price:4.1,change_bps:6}}}:{quotes:[{id:'kospi',name:'韩国综合',price:5000,change_pct:-1,status:'closed'}]}});
  await page.refresh();assert.equal(page.data.indices[0].value,'5,000.00');assert.equal(page.data.indices[0].statusText,'休市');
  assert.equal(page.data.assets[0].value,'4.1000');assert.equal(page.data.assets[0].change,'6.00 bp');assert.equal(page.data.assets[1].value,'—');
});

test('logout clears only cloud token, retaining old phone archive',async()=>{
  const h=setup();await h.login();h.storage['signal.workspace.v1']={private:'legacy'};
  h.state.respond=()=>({statusCode:200,data:{ok:true}});await h.cloud.logout();
  assert.equal(h.cloud.read(),null);assert.deepEqual(h.storage['signal.workspace.v1'],{private:'legacy'});
});

test('HK position cost follows the website RMB display rule without another FX conversion',()=>{
  const {p}=setup();const row=p.position({market:'HK',symbol:'1357.HK',quantity:20000,currency:'HKD',average_cost:3.5,cost_display_currency:'CNY',cost_value_base:59858,plan:{strategy:'回购注销高股息',sector:'互联网'}},'CNY');
  assert.equal(row.costCurrency,'CNY');assert.equal(row.costText,'2.9929');assert.equal(row.classification,'回购注销高股息 · 互联网');
});
