const {chromium}=require('playwright-core');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),ui=path.join(root,'src/quant_news_monitor/ui');
const out=path.join(root,'artifacts/release-notice-20261122');
const notice=JSON.parse(fs.readFileSync(path.join(out,'notice.json'),'utf8'));
(async()=>{
  const browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1366,height:900}});
  const read=new Set(),errors=[],layouts=[];
  let member='Harry',failAck=false,blocking=false,ackCount=0,getCount=0;
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
    const request=route.request(),endpoint=new URL(request.url()).pathname;
    if(endpoint==='/api/release-notice'){
      assert.equal(request.headers()['x-stock-workspace'],member);
      assert.equal(request.headers()['x-stock-group'],'MH');
      assert.equal(request.headers()['x-stock-shared-book'],undefined);
      if(request.method()==='POST'){
        ackCount++;
        assert.deepEqual(request.postDataJSON(),{id:notice.id});
        if(failAck)return route.fulfill({status:503,body:'Unavailable'});
        read.add(member);
      }else getCount++;
      return route.fulfill({contentType:'application/json',body:JSON.stringify({notice:read.has(member)?null:notice,ok:true})});
    }
    const name=endpoint==='/account/session.js'?'hosted_session.js':path.basename(endpoint)||'index.html';
    const file=path.join(ui,name);
    if(!fs.existsSync(file))return route.fulfill({status:404,body:''});
    let body=fs.readFileSync(file);
    if(name==='index.html')body=body.toString().replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'')
      .replace('<html lang="zh-CN">',`<html lang="zh-CN" data-hosted-user="${member}" data-workspace-group="MH" data-shared-book="chengdu">`)
      .replace('<head>','<head><script src="/account/session.js"></script>')
      .replace('</body>',(blocking?'<dialog id="existing-dialog" open>当前操作</dialog>':'')+'</body>');
    return route.fulfill({body,contentType:name.endsWith('.css')?'text/css':name.endsWith('.js')?'text/javascript':name.endsWith('.woff2')?'font/woff2':'text/html'});
  });
  const open=()=>page.locator('#release-notice[open]').waitFor();
  const dismiss=async(escape=false)=>{
    const response=page.waitForResponse(r=>r.url().endsWith('/api/release-notice')&&r.request().method()==='POST');
    if(escape)await page.keyboard.press('Escape');else await page.getByRole('button',{name:'知道了',exact:true}).click();
    await response;
  };
  try{
    await page.goto('http://notice.test/');await open();
    assert.equal(ackCount,0);
    assert.equal(await page.locator('#release-notice h3').count(),3);
    assert.equal(await page.evaluate(()=>document.activeElement.textContent),'知道了');
    for(const viewport of [{width:1366,height:900},{width:390,height:844}]){
      await page.setViewportSize(viewport);
      const layout=await page.locator('#release-notice').evaluate(n=>({width:n.offsetWidth,scrollWidth:n.scrollWidth,
        height:n.offsetHeight,scrollHeight:n.scrollHeight,font:getComputedStyle(n).fontFamily,
        border:getComputedStyle(document.querySelector('.overview-indices')).borderTop,
        headerHeight:document.querySelector('.topbar').getBoundingClientRect().height}));
      assert.ok(layout.width<viewport.width);assert.ok(layout.scrollWidth<=layout.width);
      assert.ok(layout.scrollHeight<=layout.height);assert.match(layout.font,/Kai|楷/);
      assert.equal(layout.border,'2px solid rgb(177, 201, 238)');
      await page.screenshot({path:path.join(out,`notice-${viewport.width}.png`)});
      layouts.push({...viewport,...layout});
    }
    await dismiss();assert.ok(read.has('Harry'));
    await page.reload();await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('#release-notice').count(),0);
    member='Winnie';blocking=true;
    await page.reload();await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('#release-notice').count(),0);
    await page.evaluate(()=>document.querySelector('#existing-dialog').close());await open();
    failAck=true;await dismiss(true);assert.equal(read.has('Winnie'),false);
    blocking=false;failAck=false;
    await page.reload();await open();await dismiss(true);assert.ok(read.has('Winnie'));
    await page.reload();await page.waitForLoadState('networkidle');
    assert.equal(await page.locator('#release-notice').count(),0);
    assert.deepEqual(errors,[]);assert.equal(getCount,5);assert.equal(ackCount,3);
    fs.writeFileSync(path.join(out,'ui-check.json'),JSON.stringify({layouts,errors,getCount,ackCount,read:[...read]},null,2));
    console.log(JSON.stringify({layouts,perAccount:true,noRepeat:true,escape:true,failedAckRetries:true,deferredWhileBusy:true}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
