// Opt-in native smoke test through the installed, user-authorized WeChat IDE CLI.
// Uses an isolated QA project; does not change private records or mock network access.
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const project=process.env.MINI_OFFICIAL_PROJECT;
if(!project||!path.resolve(project).startsWith(path.resolve(__dirname,'../.qa-runtime')+path.sep))throw Error('Set MINI_OFFICIAL_PROJECT to an isolated .qa-runtime project');
const install=process.env.WECHAT_IDE_HOME||'D:\\微信web开发者工具';
const exe=path.join(install,'微信开发者工具.exe');
const cli=path.join(install,'resources/app.asar.unpacked/js/common/cli/skill-index.js');
// Same official entrypoint and bootstrap as the vendor's wechatide.cmd, without shell quoting.
const bootstrap="const e=process.argv[1],a=process.argv.slice(2);process.argv=[process.execPath,e,'--electron'].concat(a);require(e)";
const results=[];let diagnostics,failure;
function call(tool,args={}){
  const flags=Object.entries(args).flatMap(([key,value])=>['--'+key,typeof value==='string'?value:JSON.stringify(value)]);
  const raw=execFileSync(exe,['-e',bootstrap,cli,'-c','Codex',tool,'--project',project,...flags],{
    cwd:install,env:{...process.env,ELECTRON_RUN_AS_NODE:'1',cwd:process.cwd()},encoding:'utf8',timeout:35000,windowsHide:true,stdio:['ignore','pipe','pipe']});
  const result=JSON.parse(raw.slice(raw.indexOf('{')));
  if(!result.ok||result.result?.success===false)throw Error(JSON.stringify(result));
  return result.result;
}
function data(key){return call('automation_page_action',{action:'getData','data-path':key}).data;}
function navigate(action,url){call('automation_navigate',{action,url});
  const page=call('automation_runtime_info',{action:'currentPage'}).currentPage;
  assert.equal(page.path,url.split('?')[0].replace(/^\//,''));}
function passed(label){results.push(label);console.log('PASS '+label);}
try{
  navigate('switchTab','/pages/research/index');
  for(let index=0;index<8;index++){
    call('automation_element_action',{action:'trigger',selector:'picker.section-select',type:'change',detail:{value:index}});
    assert.equal(data('tabIndex'),index);passed('Research picker '+index);
    if(index===2){call('automation_element_action',{action:'tap',selector:'.list-item'});
      assert.equal(data('error'),'');assert.ok(data('sections').length);passed('Company second-level detail opens');
      call('automation_navigate',{action:'navigateBack'});}
  }
  navigate('navigateTo','/pages/monitor/index?tab=feed');
  for(let index=0;index<8;index++){
    call('automation_element_action',{action:'trigger',selector:'picker.section-select',type:'change',detail:{value:index}});
    assert.equal(data('tabIndex'),index);passed('Monitor picker '+index);
  }
  for(const view of ['overview','portfolio','market','settings']){navigate('switchTab','/pages/'+view+'/index');passed('Main tab '+view);}
  assert.equal(data('version'),require('../miniprogram/config').version);
  call('automation_element_action',{action:'tap',selector:'.secondary','wait-for-selector':'.secondary'});
  const deadline=Date.now()+45000;
  while(data('checking')){if(Date.now()>deadline)throw Error('Diagnostic spinner did not settle');}
  diagnostics=data('checks');assert.equal(diagnostics.length,9);assert.ok(diagnostics.every(row=>['ok','error'].includes(row.phase)));
  passed('Nine real source checks finish with explicit results (not a network pass assertion)');
  navigate('switchTab','/pages/market/index');navigate('switchTab','/pages/settings/index');
  assert.equal(data('checking'),false);assert.equal(data('checks').length,9);passed('Returning to diagnostics preserves results and clears spinner');
  navigate('navigateTo','/pages/chart/index?target=US%3AMSFT');assert.equal(data('target'),'US:MSFT');passed('Encoded stock chart route remains decoded');
}catch(error){failure=error;console.error(error.stack);process.exitCode=1;}
finally{
  const destination=process.env.MINI_OFFICIAL_REPORT||path.resolve(__dirname,'../docs/wechat-release/qa-mobile/native-official-064.json');
  fs.writeFileSync(destination,JSON.stringify({at:new Date().toISOString(),version:require('../miniprogram/config').version,
    scope:'Official WeChat IDE navigation and native picker/tap events, isolated QA project, real wx.request, domain validation enabled. Not physical-device coverage or a full CRUD rerun.',results,diagnostics,failure:failure?.message||null},null,2));
}
