// Manual acceptance uses a disposable SQLite server; never the owner's records.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),out=path.join(root,'docs/manual/qa');

(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const server=spawn(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-u','tests/research_ui_fixture.py'],{cwd:root,windowsHide:true});
  const results=[],errors=[],errorToasts=[];let browser,stage='startup';
  const record=id=>{results.push({id,status:'passed'});console.log('PASS '+id);};
  try{
    const url=await new Promise((resolve,reject)=>{
      let output='';const timer=setTimeout(()=>reject(Error('Disposable server startup timeout')),30000);
      server.stdout.on('data',chunk=>{output+=chunk;const match=output.match(/UI_TEST_URL=(http:\/\/[^\s]+)/);if(match){clearTimeout(timer);resolve(match[1]);}});
      server.stderr.on('data',chunk=>{output+=chunk;});
      server.on('exit',code=>{clearTimeout(timer);reject(Error('Server exited '+code+': '+output));});
    });
    browser=await chromium.launch({channel:'msedge',headless:true});
    const page=await browser.newPage({viewport:{width:1440,height:1000}});
    page.setDefaultTimeout(20000);page.on('pageerror',error=>errors.push(error.message));
    await page.exposeFunction('recordManualErrorToast',message=>errorToasts.push(message));
    await page.addInitScript(()=>{
      new MutationObserver(records=>{
        for(const record of records)for(const node of record.addedNodes){
          if(node.nodeType===1&&node.matches('.toast.error'))window.recordManualErrorToast(node.textContent);
        }
      }).observe(document,{childList:true,subtree:true});
    });
    const navigate=async view=>{const button=page.locator('.nav-item[data-view-target="'+view+'"]');if(!await button.isVisible())await page.locator('#nav-market summary').click();await button.click();};
    const shot=name=>page.screenshot({path:path.join(out,name+'.png')});
    await page.goto(url);await page.waitForFunction(()=>document.querySelector('#connection-message').textContent.includes('已连接'));
    assert.equal(await page.title(),'STock');record('D01-startup');await shot('desktop-overview');

    stage='position';await navigate('portfolio');await page.locator('#add-position-button').click();
    await page.locator('#position-market').selectOption('US');await page.locator('#position-symbol').fill('MU');
    await page.locator('#position-name').fill('[说明书练习] 美光');
    await page.locator('#position-form [name="quantity"]').fill('10');await page.locator('#position-form [name="average_cost"]').fill('100');
    await page.locator('#position-form button[type="submit"]').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.length===1);
    assert.equal(await page.locator('#position-symbol').inputValue(),'');
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions[0].quantity),10);
    await page.locator('#portfolio-principal-input').fill('10000');await page.locator('#portfolio-principal-save').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.summary.principal_cny===10000);
    for(const [action,quantity,price,total,cost]of [['加仓','10','120',20,110],['减仓','5','130',15,110]]){
      await page.locator('.portfolio-actions button[aria-label^="'+action+'"]').click();
      await page.locator('#position-adjust-form [name="quantity"]').fill(quantity);await page.locator('#position-adjust-form [name="execution_price"]').fill(price);
      await page.locator('#position-adjust-submit').click();await page.waitForFunction(total=>state.dashboard.portfolio.positions[0].quantity===total,total);
      assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions[0].average_cost),cost);
    }
    await page.locator('#portfolio-sort-key').selectOption('total_pnl');await shot('desktop-portfolio');record('D02-position-principal-adjust-sort');
    page.once('dialog',dialog=>dialog.dismiss());await page.locator('#portfolio-clear-button').click();
    assert.equal(await page.evaluate(()=>state.dashboard.portfolio.positions.length),1);record('D03-cancel-clear');

    stage='research';await navigate('research');await page.locator('#research-tabs [data-tab="cards"]').click();await page.locator('#strategy-new').click();
    const form=page.locator('#strategy-editor');
    for(const [name,value]of Object.entries({name:'[说明书练习] 美光研究',target:'US:MU',data_as_of:'2026-10-11',facts:'练习资料，尚未核验真实经营情况。',bullish_conditions:'收入与现金流改善',bullish_invalidation:'经营或估值条件恶化'}))await form.locator('[name="'+name+'"]').fill(value);
    await form.getByRole('button',{name:'添加证据 / 反证'}).click();
    await form.locator('.strategy-evidence-row [name="url"]').fill('https://example.com/stock-manual-practice');
    await form.locator('.strategy-evidence-row [name="excerpt"]').fill('说明书练习线索，不是真实公告。');
    await form.getByRole('button',{name:'保存研究版本'}).click();await page.waitForFunction(()=>researchState.cards?.items?.length===1);
    let card=page.locator('#strategy-cards .strategy-card');await card.locator('summary').click();
    assert.match(await card.textContent(),/v1/);await card.getByRole('button',{name:'编辑 / 复盘'}).click();
    await form.locator('[name="review"]').fill('练习：记录本次判断偏差。');await form.getByRole('button',{name:'保存研究版本'}).click();
    await page.waitForFunction(()=>researchState.cards.items[0].version===2);card=page.locator('#strategy-cards .strategy-card');
    if(!await card.evaluate(node=>node.open))await card.locator('summary').click();
    await shot('desktop-research');await card.getByRole('button',{name:'版本与原始记录'}).click();
    await page.locator('#research-detail-dialog').waitFor({state:'visible'});await page.locator('#research-detail-dialog .close-dialog').first().click();record('D04-research-create-review-history');

    stage='landscape';await page.locator('#research-tabs [data-tab="cards"]').click();await page.locator('#company-research-views [data-tab="landscape"]').click();
    await page.waitForFunction(()=>document.querySelectorAll('#company-list .company-row').length===25);
    await page.locator('#company-search').fill('Microsoft');assert.equal(await page.locator('#company-list .company-row').count(),1);
    await page.locator('#company-reset').click();record('D05-landscape-search');

    stage='etf';await page.locator('#nav-market summary').click();await page.locator('#market-nav [data-tab="etf"]').click();
    await page.locator('.etf-import summary').click();
    await page.locator('#etf-import-file').setInputFiles({name:'manual-test.csv',mimeType:'text/csv',buffer:Buffer.from('Company,Symbol,Weight\nMicrosoft,MSFT,70\nApple,AAPL,30\n')});
    await page.locator('#etf-import-date').fill('2026-10-11');await page.locator('#etf-import-form button[type="submit"]').click();
    await page.waitForFunction(()=>researchState.etf?.payload?.funds?.IGV?.holdings?.length===2);
    await page.locator('#etf-fund-tabs button').filter({hasText:'IGV'}).click();
    const downloadPromise=page.waitForEvent('download');downloadPromise.catch(()=>{});
    await page.locator('#etf-holdings-export').click();const download=await downloadPromise;
    await download.saveAs(path.join(out,'practice-igv-export.csv'));assert.ok(fs.statSync(path.join(out,'practice-igv-export.csv')).size>20);
    await shot('desktop-etf');record('D06-etf-import-export');

    stage='news';await navigate('overview');await page.locator('#manual-news-button').click();await page.locator('#manual-watch-select').selectOption('US:MU');
    await page.locator('#manual-form [name="title"]').fill('[说明书练习] 美光收入增长');await page.locator('#manual-form [name="summary"]').fill('纯练习文字，非真实新闻：美光收入增长。');
    await page.locator('#manual-form [name="url"]').fill('https://example.com/stock-manual-practice');await page.locator('#manual-form button[type="submit"]').click();
    await page.locator('#manual-dialog').waitFor({state:'hidden'});
    assert.equal(await page.locator('#manual-form [name="title"]').inputValue(),'');
    await navigate('feed');await page.waitForFunction(()=>document.querySelectorAll('#all-news .news-row').length>0,null,{timeout:45000});
    await page.locator('#news-search').fill('说明书练习');await page.locator('#all-news .news-row').first().click();
    await page.locator('#detail-dialog').waitFor({state:'visible'});assert.equal(await page.locator('#detail-link').getAttribute('href'),'https://example.com/stock-manual-practice');
    await shot('desktop-news-detail');await page.locator('#detail-dialog .close-dialog').first().click();
    await navigate('overview');await navigate('feed');assert.equal(await page.locator('#news-search').inputValue(),'说明书练习');record('D07-news-analysis-detail-filter-memory');

    stage='watchlist';await navigate('watchlist');await page.locator('#add-stock-button').click();
    await page.locator('#stock-form [name="market"]').selectOption('US');await page.locator('#stock-form [name="symbol"]').fill('MSFT');
    await page.locator('#stock-form [name="name"]').fill('[说明书练习] 微软');await page.locator('#stock-form button[type="submit"]').click();
    await page.locator('#stock-dialog').waitFor({state:'hidden'});assert.equal(await page.locator('#stock-form [name="symbol"]').inputValue(),'');
    await page.waitForFunction(()=>state.dashboard.watchlist.some(item=>item.symbol==='MSFT'));record('D10-watchlist-save-and-reset');

    stage='navigation';for(const view of ['overview','portfolio','movements','social','assets','korea-stocks','feed','alerts','watchlist','research','settings']){await navigate(view);assert.equal(await page.locator('.view.active').getAttribute('data-view'),view);}
    for(const tab of ['cards','etf','landscape','earnings','forecasts','inputs','stats']){
      await navigate('research');
      const group=tab==='etf'?'#nav-market':['forecasts','inputs','stats'].includes(tab)?'#nav-backtest':'#nav-research';
      if(!await page.locator(group).evaluate(node=>node.open))await page.locator(group+' summary').click();
      if(tab==='landscape')await page.locator('#research-tabs [data-tab="cards"]').click();
      if(tab==='stats')await page.locator('#backtest-tabs [data-tab="inputs"]').click();
      await page.locator((tab==='etf'?'#market-nav':tab==='landscape'?'#company-research-views':tab==='stats'?'#research-evidence-views':group==='#nav-backtest'?'#backtest-tabs':'#research-tabs')+' [data-tab="'+tab+'"]').click();
    }
    record('D08-all-pages-and-research-tabs');
    await navigate('portfolio');page.once('dialog',dialog=>dialog.accept());await page.locator('#portfolio-clear-button').click();
    await page.waitForFunction(()=>state.dashboard.portfolio.positions.length===0);assert.equal(await page.evaluate(()=>state.dashboard.portfolio.summary.principal_cny),10000);
    await navigate('research');await page.locator('#research-tabs [data-tab="cards"]').click();await page.waitForFunction(()=>researchState.cards?.items?.length===1);record('D09-clear-preserves-principal-and-research');
    assert.deepEqual(errors,[]);assert.deepEqual(errorToasts,[]);console.log('PASS: '+results.length+' manual desktop workflow groups; disposable SQLite, no owner data.');
  }catch(error){results.push({id:stage,status:'failed',error:error.message});throw error;}
  finally{
    fs.writeFileSync(path.join(out,'desktop-workflows.json'),JSON.stringify({scope:'Headless Edge + real local HTTP/SQLite in TemporaryDirectory; synthetic practice data; no live provider or Windows popup acceptance',version:'0.6.1-direct',results,errors,errorToasts},null,2));
    if(browser)await browser.close();server.kill();if(server.exitCode===null)await new Promise(resolve=>server.once('exit',resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
