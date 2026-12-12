const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');

function setup(funds,selected=Object.keys(funds)[0]) {
  class Element {
    constructor(tag,text=''){this.tag=tag;this.children=[];this.text=String(text);this.dataset={};this.style={};this.attributes={};this.value='';this.classList={toggle(){}};}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){this.children=children;this.text='';}
    set textContent(value){this.text=String(value);this.children=[];}
    get textContent(){return this.text+this.children.map(row=>row.textContent??String(row)).join(' ');}
    setAttribute(key,value){this.attributes[key]=value;}
    getAttribute(key){return this.attributes[key];}
    addEventListener(){}
    click(){}
  }
  const nodes=new Map();let exported;
  const node=id=>{if(!nodes.has(id))nodes.set(id,new Element('div'));return nodes.get(id);};
  class TestURL extends URL {static createObjectURL(blob){exported=blob;return 'blob:test';}static revokeObjectURL(){}}
  const context=vm.createContext({URL:TestURL,URLSearchParams,Blob,
    document:{addEventListener(){},getElementById:node},window:{setTimeout(){}},
    el:(tag,css,text='')=>new Element(tag,text),instrumentName:row=>row.name||row.target,
    instrumentBriefNode:()=>new Element('small'),funds,selected});
  vm.runInContext(fs.readFileSync('src/quant_news_monitor/ui/research.js','utf8'),context);
  vm.runInContext('researchState.etf={payload:{funds}};researchState.etfSelected=selected;researchState.etfSymbols=Object.keys(funds)',context);
  node('etf-holding-type').value='all';node('etf-holding-sort').value='weight-desc';node('etf-overlap-filter').value='unique';
  return {node,run:code=>vm.runInContext(code,context),exported:()=>exported};
}
const makeFund=(weight_basis,holdings)=>({as_of:'2026-11-27',weight_basis,holdings,
  source_url:'https://example.org/issuer',provenance:weight_basis==='index_reference'?'参考指数成分，不是产品实际持仓':'发行商原始披露'});
const derivative=makeFund('notional_exposure',[{name:'INTC SWAP',symbol:'',type:'swap',weight:200.0206},{name:'US Dollars',symbol:'',type:'cash',weight:100}]);
const reference=makeFund('index_reference',[{name:'Gold miners ETF',symbol:'GDX',type:'fund',weight:77.51},{name:'Junior miners ETF',symbol:'GDXJ',type:'fund',weight:22.49}]);
const ordinary=makeFund('net_assets',[{name:'Cloudflare',symbol:'NET',key:'US:NET',type:'stock',weight:100}]);

test('issuer disclosure renders actual counts, distinct weight labels and Chinese derivative types',()=>{
  for(const [symbol,fund,label,type] of [['INTW',derivative,'披露名义敞口 / 权重','互换'],['GDXU',reference,'参考指数权重','基金']]){
    const page=setup({[symbol]:fund,BUG:ordinary},symbol);
    page.run('renderEtfResearch(true)');
    assert.match(page.node('etf-comparison').textContent,/不适用 \/ 2/);
    assert.ok(page.node('etf-comparison').textContent.includes(label));
    assert.ok(page.node('etf-holdings-list').textContent.includes(label));
    assert.ok(page.node('etf-holdings-list').textContent.includes(type));
    assert.match(page.node('etf-selected-source').textContent,/2026-11-27/);
    for(const id of ['etf-selected-source','etf-holdings-list','etf-research-focus'])assert.doesNotMatch(page.node(id).textContent,/undefined/);
  }
});

test('unique and empty comparisons explain excluded exposure instead of claiming complete uniqueness',()=>{
  const page=setup({INTW:derivative,BUG:ordinary});
  page.run('renderEtfResearch(true)');
  assert.match(page.node('etf-overlap-count').textContent,/名义敞口及参考指数未参与/);
  assert.match(page.node('etf-overlap-count').textContent,/不能据此认定.*独有持仓/);
  assert.match(page.node('etf-overlap-list').textContent,/不可比/);
  page.node('etf-overlap-filter').value='shared';page.run('renderEtfResearch(true)');
  assert.match(page.node('etf-overlap-list').textContent,/名义敞口及参考指数成分不参与/);
  assert.doesNotMatch(page.node('etf-overlap-matrix').textContent,/0\.00 点/);
});

test('CSV export preserves original weights and dates with correct notional/index type and header',async()=>{
  for(const [symbol,fund,label,type,weight] of [['INTW',derivative,'披露名义敞口 / 权重(%)','互换','200.0206'],['GDXU',reference,'参考指数权重(%)','基金','77.51'],['BUG',ordinary,'净资产权重(%)','股票','100']]){
    const page=setup({[symbol]:fund});page.run('exportEtfHoldings()');
    const csv=await page.exported().text();
    assert.ok(csv.split('\r\n')[0].includes(label));assert.ok(csv.includes(`"${type}"`));
    assert.ok(csv.includes(`"${weight}"`));assert.match(csv,/2026-11-27/);assert.doesNotMatch(csv,/undefined/);
    if(symbol!=='BUG')assert.ok(!csv.split('\r\n')[0].includes('净资产权重'));
  }
});
