const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function setup() {
  const controls = new Map(['key-input','key-save','key-clear','key-status','key-test','provider','model','url','url-row']
    .map(name => ['analysis-' + name, {value:'', disabled:false, textContent:'',options:[],add(item){this.options.push(item);}}]));
  const providers={openai:{label:'OpenAI',model:'gpt-5-mini',base_url:'https://api.openai.com/v1'},
    zhipu:{label:'智谱',model:'glm-test',base_url:'https://open.bigmodel.cn/api/paas/v4'},custom:{label:'自定义',model:'',base_url:''}};
  const status={provider:'openai',...providers.openai,configured:false,source:'none',providers};
  const requests=[], messages=[], storage=[];
  const context=vm.createContext({console, URLSearchParams, AbortController,status,Option:class {constructor(label,value){this.label=label;this.value=value;}},
    document:{addEventListener(){},getElementById(id){return controls.get(id);}},
    window:{setTimeout,clearTimeout},localStorage:{getItem(){return null;},setItem(...args){storage.push(args);}}});
  const run=code=>vm.runInContext(code,context);
  run(fs.readFileSync('src/quant_news_monitor/ui/app.js','utf8'));
  run(fs.readFileSync('src/quant_news_monitor/ui/settings_view.js','utf8'));
  context.notify=(message,type)=>messages.push({message,type});
  context.request=async(path,options)=>{requests.push({path,body:options.body});return {...status,provider:options.body.provider,model:options.body.model,
    base_url:options.body.base_url,configured:!options.body.clear,source:options.body.clear?'none':'windows_dpapi'};};
  run(`state.dashboard={settings:{api_credential:status}};showToast=notify;api=request;refreshDashboard=async()=>{};renderAnalysisCredential(status);`);
  return {run,context,controls,requests,messages,storage};
}

test('save sends key only to credential API and clears password immediately', async()=>{
  const t=setup();const key='sk-synthetic-credential-for-tests-only';
  t.controls.get('analysis-key-input').value=key;
  const pending=t.run('saveAnalysisCredential()');
  assert.equal(t.controls.get('analysis-key-input').value,'');
  assert.equal(t.controls.get('analysis-key-save').disabled,true);
  await pending;
  assert.equal(t.requests[0].path,'/api/analysis/credential');
  assert.equal(t.requests[0].body.api_key,key);
  assert.equal(t.requests.length,1);
  assert.equal(t.storage.length,0);
  assert.equal(t.controls.get('analysis-key-input').value,'');
  assert.equal(t.controls.get('analysis-key-save').disabled,false);
  assert.match(t.controls.get('analysis-key-status').textContent,/尚不代表连接成功/);
  assert.ok(t.messages.every(item=>!item.message.includes(key)));
  assert.ok(!t.run('JSON.stringify(state)').includes(key));
});

test('clear omits any typed password and returns to unconfigured status',async()=>{
  const t=setup();t.controls.get('analysis-key-input').value='discard-me';
  await t.run('saveAnalysisCredential(true)');
  assert.equal(t.requests[0].body.clear,true);
  assert.equal(t.requests[0].body.provider,'openai');
  assert.ok(!('api_key' in t.requests[0].body));
  assert.equal(t.controls.get('analysis-key-input').value,'');
  assert.match(t.controls.get('analysis-key-status').textContent,/未配置/);
});

test('network failure leaves field blank and allows retry without exposing secret',async()=>{
  const t=setup();t.controls.get('analysis-key-input').value='sk-synthetic-credential-for-tests-only';
  t.context.request=async()=>{throw Error('本机密钥无法保存');};
  t.run('api=request');
  await t.run('saveAnalysisCredential()');
  assert.equal(t.controls.get('analysis-key-input').value,'');
  assert.equal(t.controls.get('analysis-key-save').disabled,false);
  assert.equal(t.messages[0].message,'本机密钥无法保存');
});

test('environment-managed key disables local controls without revealing any key',()=>{
  const t=setup();t.run("renderAnalysisCredential({...status,configured:true,source:'environment'})");
  for(const id of ['analysis-key-input','analysis-key-save','analysis-key-clear'])assert.equal(t.controls.get(id).disabled,true);
  assert.match(t.controls.get('analysis-key-status').textContent,/环境变量/);
});

test('provider switch clears a typed key and background rendering preserves the edited model',async()=>{
  const t=setup();
  t.controls.get('analysis-key-input').value='previous-provider-secret';
  t.controls.get('analysis-provider').value='zhipu';
  t.run("editAnalysisCredential('provider')");
  assert.equal(t.controls.get('analysis-key-input').value,'');
  assert.equal(t.controls.get('analysis-model').value,'glm-test');
  t.controls.get('analysis-model').value='glm-account-model';
  t.run("editAnalysisCredential('model');renderAnalysisCredential(status)");
  await t.run('saveAnalysisCredential()');
  assert.deepEqual({...t.requests[0].body},{provider:'zhipu',model:'glm-account-model',base_url:'https://open.bigmodel.cn/api/paas/v4'});
  await t.run('testAnalysisConnection()');
  assert.equal(t.requests[1].path,'/api/analysis/test');
  assert.ok(!('api_key' in t.requests[1].body));
});
