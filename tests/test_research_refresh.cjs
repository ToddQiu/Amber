const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function research() {
  const nodes = new Map(), reads = [], paints = [];
  function node() {
    const classes = new Set();
    return {
      value:"", dataset:{}, attrs:{}, children:[], disabled:false,
      setAttribute(key, value){this.attrs[key] = value;},
      replaceChildren(...items){this.children = items;},
      append(item){this.children.push(item);},
      classList:{add:key=>classes.add(key), remove:key=>classes.delete(key), contains:key=>classes.has(key)}
    };
  }
  function get(id) {
    if (!nodes.has(id)) nodes.set(id, node());
    return nodes.get(id);
  }
  const context = vm.createContext({
    URLSearchParams, el:node, emptyState:node,
    document:{getElementById:get, querySelector:get, querySelectorAll:()=>[], addEventListener(){}},
    api:path=>new Promise((resolve, reject)=>reads.push({path,resolve,reject}))
  });
  const run = code=>vm.runInContext(code, context);
  run(fs.readFileSync("src/quant_news_monitor/ui/research.js", "utf8"));
  const state = run("researchState");
  context.renderStrategyCards = data => paints.push(["cards",data.items[0]]);
  context.renderCompanyLandscape = () => paints.push(["landscape",state.landscape.reviewed_at]);
  context.renderEtfResearch = force => paints.push(["etf",force]);
  const refresh = (silent=true)=>context.refreshResearch({silent});
  return {get, refresh, reads, paints, state};
}

test("research keeps the last result through navigation, slow polls, outages and recovery", async()=>{
  const {get,refresh,reads,paints,state} = research();
  const button = get("research-refresh"), status = get("research-request-status");
  const first = refresh();
  assert.equal(status.hidden, false);
  assert.equal(status.children.length, 4);
  await refresh();
  assert.equal(reads.length, 1);
  reads[0].resolve({items:["A"],total:1});
  await first;
  assert.equal(status.hidden,true);
  const old = state.cards, skeleton = status.children;
  const poll = refresh();
  assert.equal(button.disabled, false);
  assert.equal(button.attrs["aria-busy"], "false");
  assert.equal(status.children,skeleton);
  reads[1].resolve({items:["A"],total:1});
  await poll;
  assert.deepEqual(paints,[["cards","A"]]);
  assert.equal(state.cards,old);
  const outage = refresh();
  reads[2].reject(new Error("offline"));
  await outage;
  assert.equal(state.cards,old);
  assert.equal(paints.length,1);
  assert.match(get("research-notice").textContent,/offline/);
  const recovery = refresh();
  reads[3].resolve({items:["A"],total:1});
  await recovery;
  assert.equal(get("research-notice").hidden,true);
  const changed = refresh();
  reads[4].resolve({items:["B"],total:1});
  await changed;
  assert.deepEqual(paints.at(-1),["cards","B"]);
  assert.equal(status.children,skeleton);
});

test("manual filters and saves supersede a poll, and late responses cannot switch tabs",async()=>{
  const {get,refresh,reads,paints,state} = research();
  const first = refresh();
  get("strategy-search").value = "NVDA";
  const filter = refresh(false);
  await refresh();
  assert.equal(reads.length,2);
  assert.match(reads[1].path,/search=NVDA/);
  reads[1].resolve({items:["NVDA"],total:1});
  await filter;
  reads[0].resolve({items:["obsolete"],total:1});
  await first;
  assert.deepEqual(paints,[["cards","NVDA"]]);
  const manual = refresh(false);
  assert.equal(get("research-refresh").disabled,true);
  reads[2].resolve({items:["saved"],total:1});
  await manual;
  const late = refresh();
  state.tab = "landscape";
  const landscape = refresh();
  assert.equal(get("research-cards-panel").hidden,true);
  assert.equal(get("research-landscape-panel").hidden,false);
  reads[4].resolve({reviewed_at:"today"});
  await landscape;
  reads[3].reject(new Error("old tab"));
  await late;
  assert.equal(get("research-notice").hidden,true);
  state.tab = "cards";
  const back = refresh();
  assert.equal(get("research-cards-panel").hidden,false);
  assert.equal(get("research-request-status").hidden,true);
  assert.deepEqual(paints.at(-1),["cards","saved"]);
  const count = paints.length;
  reads[5].resolve({items:["saved"],total:1});
  await back;
  assert.equal(paints.length,count);
});

test("a new background tick updates the research summary without replacing forecast rows",async()=>{
  const {state,refresh,reads,get} = research();
  state.tab = "forecasts";
  const data = {settings:{},summary:{total:0},runtime:{},records:[],total:0};
  const first = refresh();
  reads[0].resolve(data);
  await first;
  const rows = get("research-records").children;
  const poll = refresh();
  reads[1].resolve({...data,runtime:{last_tick:"2026-12-28T10:00:00Z"}});
  await poll;
  assert.equal(get("research-records").children,rows);
  assert.doesNotMatch(get("research-runtime").textContent,/等待后台启动/);
});

test("ETF silent polls keep recent funds and let the panel skip unchanged results",async()=>{
  const {state,refresh,reads,get,paints} = research();
  state.tab = "etf";
  state.etfSymbols = ["IGV"];
  const fund = {as_of:"2026-12-18"};
  const first = refresh();
  reads[0].resolve({items:[]});
  await new Promise(setImmediate);
  reads[1].resolve({fund});
  await first;
  const oldStatus = get("etf-load-status").textContent;
  const poll = refresh();
  reads[2].resolve({items:[]});
  await new Promise(setImmediate);
  assert.equal(state.etf.payload.funds.IGV,fund);
  assert.equal(get("etf-load-status").textContent,oldStatus);
  reads[3].resolve({fund});
  await poll;
  assert.deepEqual(paints.at(-1),["etf",undefined]);
});
