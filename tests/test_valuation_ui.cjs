const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const C=require('../src/quant_news_monitor/ui/valuation_core.js');

function setup() {
  const nodes=new Map(), requests=[];
  class Element {
    constructor(){this.listeners={};this.value='';this.textContent='';this.hidden=false;this.fields=[];}
    addEventListener(type,fn){this.listeners[type]=fn;}
    append(node){if(node.id)nodes.set(node.id,node);}
    querySelector(selector){return node(selector.slice(1));}
    querySelectorAll(){return this.fields;}
    set innerHTML(html){
      this.html=html;this.fields=[];
      for(const m of html.matchAll(/<(input|select)\b([^>]*\bname="([^"]+)"[^>]*)>([\s\S]*?)(?=<input|<select|$)/g)){
        const field=new Element();field.name=m[3];
        if(m[1]==='input')field.value=/value="([^"]*)"/.exec(m[2])?.[1]||'';
        else {const opts=[...m[4].split('</select>')[0].matchAll(/<option value="([^"]+)"([^>]*)>/g)];field.value=(opts.find(x=>x[2].includes('selected'))||opts[0])?.[1]||'';}
        this.fields.push(field);
      }
    }
    get innerHTML(){return this.html;}
  }
  function node(id){if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);}
  node('val-form').elements=Object.fromEntries(['name','target','currency','data_as_of','price_as_of','source_url','notes'].map(k=>[k,new Element()]));
  const context=vm.createContext({window:{STockValuation:C},document:{getElementById:node,createElement:()=>new Element()},
    uiIcon:()=>({outerHTML:'<svg></svg>'}),MutationObserver:class{observe(){}},
    localStorage:{getItem(){return null;},setItem(){}},URL,confirm:()=>true,
    api:async(url,options)=>{
      if(!options)return {items:[],total:0};
      const payload=JSON.parse(options.body);
      return new Promise(resolve=>requests.push({payload,resolve}));
    }});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../src/quant_news_monitor/ui/valuation.js'),'utf8'),context);
  const field=name=>node('val-fields').fields.find(x=>x.name===name);
  const edit=(name,value)=>{const f=field(name);assert.ok(f,name);f.value=String(value);node('val-form').listeners.input({target:f});return f;};
  const calculate=()=>node('val-form').listeners.submit({preventDefault(){}});
  const example=()=>node('val-example').onclick();
  return {node,field,edit,calculate,example,requests};
}

test('changing multiples clears incompatible metrics even after the select input event',()=>{
  const e=setup();e.node('val-method').value='multiples';e.node('val-method').onchange();e.example();
  for(const type of ['pb','ps','ev_ebitda','pe']){
    const selector=e.edit('multiple_type',type);
    e.node('val-form').listeners.change({target:selector});
    assert.equal(e.field('measure').value,'');assert.equal(e.field('multiple').value,'');
    e.calculate();assert.ok(e.node('val-error').textContent);assert.equal(e.node('val-save').disabled,true);
    e.edit('measure',5);e.edit('multiple',20);
  }
});

test('editing during save retains the committed identity and version without losing the draft',async()=>{
  const e=setup();e.example();
  const first=e.node('val-save').onclick();assert.equal(e.requests.length,1);
  e.edit('growth',12);e.calculate();
  e.requests[0].resolve({id:'valuation-1',version:1});await first;
  assert.equal(e.field('growth').value,'12');assert.match(e.node('val-status').textContent,/当前输入尚未保存/);
  const second=e.node('val-save').onclick();
  assert.equal(e.requests[1].payload.id,'valuation-1');assert.equal(e.requests[1].payload.base_version,1);
  e.edit('growth',13);e.calculate();
  e.requests[1].resolve({id:'valuation-1',version:2});await second;
  const third=e.node('val-save').onclick();
  assert.equal(e.requests[2].payload.id,'valuation-1');assert.equal(e.requests[2].payload.base_version,2);
  assert.equal(e.requests[2].payload.snapshot.inputs.growth,'13');
  e.requests[2].resolve({id:'valuation-1',version:3});await third;
});

test('a save completing after a new research context never attaches the old identity',async()=>{
  const e=setup();e.example();const saving=e.node('val-save').onclick();
  e.node('val-new').onclick();e.example();
  e.requests[0].resolve({id:'old-record',version:1});await saving;
  const next=e.node('val-save').onclick();assert.equal(e.requests[1].payload.id,undefined);
  assert.equal(e.requests[1].payload.base_version,0);
  e.requests[1].resolve({id:'new-record',version:1});await next;
});
