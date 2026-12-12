const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const XLSX=require('../.qa-runtime/xlsx/node_modules/xlsx');
const automator=require('../.qa-runtime/node_modules/miniprogram-automator');
const timer=setTimeout(()=>process.exit(1),90000);
(async()=>{
  const mini=await automator.connect({wsEndpoint:'ws://127.0.0.1:9420'});if(!mini)throw Error('No native automation');
  const mocked=[],exceptions=[];mini.on('exception',value=>exceptions.push(value));
  async function mock(name,fn){await mini.mockWxMethod(name,fn);mocked.push(name);}
  try{
    const book=XLSX.utils.book_new();XLSX.utils.book_append_sheet(book,XLSX.utils.aoa_to_sheet([['持仓日期','2026-10-05'],['公司','代码','权重','类型'],['[合成] 测试公司','TEST',99,'stock'],['现金','USD',1,'cash']]),'WCLD');
    const buffer=XLSX.write(book,{type:'array',bookType:'xlsx'});
    await mini.evaluate(bytes=>{getApp().__signalQAFiles={bytes,storage:{},fileMode:'xlsx'};},Array.from(new Uint8Array(buffer)));
    await mock('getStorageSync',key=>getApp().__signalQAFiles.storage[key]);
    await mock('setStorageSync',(key,value)=>{getApp().__signalQAFiles.storage[key]=JSON.parse(JSON.stringify(value));});
    await mock('request',options=>options.fail({errMsg:'[Synthetic] no network'}));
    // The SDK mock serializes callback arguments for these two APIs; use an app-context
    // replacement so the real callback functions receive the synthetic ArrayBuffer.
    await mini.evaluate(()=>{const value=getApp().__signalQAFiles;value.methods={chooseMessageFile:wx.chooseMessageFile,getFileSystemManager:wx.getFileSystemManager};
      wx.chooseMessageFile=options=>options.success({tempFiles:[{path:'/synthetic-test-file',size:1000}]});
      wx.getFileSystemManager=()=>({readFile(options){const store=getApp().__signalQAFiles;options.success({data:store.fileMode==='xlsx'?new Uint8Array(store.bytes).buffer:store.backup});}});
    });
    await mock('showModal',{confirm:true});
    let page=await mini.switchTab('/pages/research/index');await page.callMethod('tabChange',{currentTarget:{dataset:{key:'etf'}}});
    await page.callMethod('importWorkbook');await page.waitFor(100);
    let result=await mini.evaluate(()=>getApp().__signalQAFiles);
    const key='signal.workspace.v1';assert.ok(result.storage[key],'Native file callbacks did not finish: '+JSON.stringify({keys:Object.keys(result.storage),exceptions}));
    assert.equal(result.storage[key].funds.WCLD.holdings.length,2);assert.equal(result.storage[key].funds.WCLD.as_of,'2026-10-05');
    await mini.evaluate(()=>{const store=getApp().__signalQAFiles;store.fileMode='json';store.storage['signal.workspace.v1'].account={principal:2000,cash:100,rates:{CNY:1,USD:7,HKD:null,KRW:null}};
      store.backup=JSON.stringify(store.storage['signal.workspace.v1']);store.storage['signal.workspace.v1'].account.cash=0;});
    page=await mini.switchTab('/pages/settings/index');await page.callMethod('restore');await page.waitFor(100);
    result=await mini.evaluate(()=>getApp().__signalQAFiles);assert.equal(result.storage[key].account.cash,100);assert.equal(result.storage[key].funds.WCLD.holdings.length,2);
    assert.deepEqual(exceptions,[]);
    const out=path.resolve(__dirname,'../docs/wechat-release/qa-parity/native-files-0.5.json');
    fs.writeFileSync(out,JSON.stringify({scope:'Native IDE; mocked file picker/filesystem/in-memory storage; never real private data',passed:['SheetJS ArrayBuffer XLSX import','Backup restore including ETF/cash'],exceptions},null,2));
    console.log('Native XLSX and backup restore passed with isolated synthetic files.');
  }finally{
    await mini.evaluate(()=>{const value=getApp().__signalQAFiles;if(value&&value.methods){wx.chooseMessageFile=value.methods.chooseMessageFile;wx.getFileSystemManager=value.methods.getFileSystemManager;}}).catch(()=>{});
    for(const name of mocked.reverse())await mini.restoreWxMethod(name).catch(()=>{});
    await mini.evaluate(()=>{delete getApp().__signalQAFiles;}).catch(()=>{});
    await mini.switchTab('/pages/research/index').catch(()=>{});mini.disconnect();clearTimeout(timer);
  }
})().catch(error=>{clearTimeout(timer);console.error(error.stack);process.exitCode=1;});
