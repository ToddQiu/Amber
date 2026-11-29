// Real desktop UI with a disposable database and explicitly synthetic chart responses.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..'),out=path.join(root,'output/qa/minute-charts');
const assetNames={GOLD:'黄金期货 · COMEX',BTC:'Bitcoin',OIL:'WTI 原油期货',US5Y:'五年期美债收益率'};

function chart(query){
  const mode=query.get('mode'),period=query.get('period'),symbol=query.get('symbol');
  const step=mode==='intraday'?60:mode==='daily'?86400:604800;
  const count=mode==='intraday'?(query.get('market')==='ASSET'&&symbol==='BTC'?300:480):60;
  const candles=Array.from({length:count},(_,i)=>{
    const timestamp=1788393600+i*step,open=100+i*.03,close=open+(i%2?.65:-.4);
    return {timestamp,datetime:new Date(timestamp*1000).toISOString(),date:new Date(timestamp*1000).toISOString().slice(0,10),
      session:i<60?'pre':i>420?'post':'regular',open,high:open+1.1,low:open-.8,close,volume:100+i*10};
  });
  return {mode,period,kind:mode==='intraday'?'intraday':'candlestick',interval:mode==='intraday'?'1m':mode==='daily'?'1d':'1wk',
    symbol,extended_hours:query.get('market')==='US'&&mode==='intraday',exchange_timezone:'America/New_York',
    source:'[合成验收数据] 非真实报价',source_url:'https://example.com/test-chart',
    note:'[合成验收数据] 1 分钟 OHLC；不是真实行情。',candles,
    stats:{latest:candles.at(-1).close,high:candles.at(-1).high,low:99.2,change_pct:1,points:count,previous_close:100,latest_timestamp:candles.at(-1).timestamp},
    technical:{headline:'[合成验收] 技术指标对齐检查',stance:'中性',summary:'测试资料',indicators:[],signals:[],
      overlays:[{key:'ma5',label:'MA5',values:candles.map(row=>row.open+.2)}]},
  };
}

(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const server=spawn(path.join(root,'.venv/Scripts/python.exe'),['-X','utf8','-u','tests/research_ui_fixture.py'],{cwd:root,windowsHide:true});
  const cases=[],errors=[];let browser;
  try{
    const url=await new Promise((resolve,reject)=>{
      let output='';const timer=setTimeout(()=>reject(Error('Fixture startup timeout')),30000);
      server.stdout.on('data',chunk=>{output+=chunk;const match=output.match(/UI_TEST_URL=(http:\/\/[^\s]+)/);if(match){clearTimeout(timer);resolve(match[1]);}});
      server.stderr.on('data',chunk=>output+=chunk);
      server.on('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code+': '+output));});
    });
    browser=await chromium.launch({channel:'msedge',headless:true});
    for(const [width,height] of [[1440,1000],[390,844]]){
      const page=await browser.newPage({viewport:{width,height}});let fail=false;
      page.on('pageerror',error=>errors.push(error.message));
      await page.route('**/api/assets',async route=>{
        const response=await route.fetch(),data=await response.json();
        data.assets=Object.entries(assetNames).map(([key,name])=>({key,name,price:100,currency:key==='US5Y'?'%':'USD',price_time:'2026-09-03T08:00:00Z',source:'[合成验收]',source_url:'https://example.com/test',quote_status:'stale'}));
        await route.fulfill({response,json:data});
      });
      await page.route('**/api/portfolio/chart?**',route=>fail
        ?route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'[验收] 来源连接中断'})})
        :route.fulfill({contentType:'application/json',body:JSON.stringify(chart(new URL(route.request().url()).searchParams))}));
      await page.goto(url);await page.waitForFunction(()=>state.dashboard);
      const loaded=async()=>{
        try{await page.waitForFunction(()=>!state.portfolioChartLoading&&document.querySelector('#portfolio-chart-canvas')._portfolioChartGeometry?.data===state.portfolioChartData);}
        catch(error){console.error(await page.evaluate(()=>({item:state.portfolioChartItem,loading:state.portfolioChartLoading,data:state.portfolioChartData?.symbol,
          open:document.querySelector('#portfolio-chart-dialog').open,status:document.querySelector('#portfolio-chart-status').textContent,
          note:document.querySelector('#portfolio-chart-note').textContent})));await page.screenshot({path:path.join(out,'failure-'+width+'.png')});throw error;}
      };
      const check=async label=>{
        await loaded();
        const metrics=await page.evaluate(()=>{
          const canvas=document.querySelector('#portfolio-chart-canvas'),ctx=canvas.getContext('2d');
          const pixels=ctx.getImageData(0,0,canvas.width,Math.floor(canvas.height*.6)).data;
          let up=0,down=0;
          for(let i=0;i<pixels.length;i+=4){if(pixels[i]===12&&pixels[i+1]===138&&pixels[i+2]===98)up++;if(pixels[i]===201&&pixels[i+1]===75&&pixels[i+2]===85)down++;}
          const dialog=document.querySelector('#portfolio-chart-dialog').getBoundingClientRect();
          const article=document.querySelector('#portfolio-chart-dialog article');
          const controls=document.querySelector('.portfolio-chart-controls').getBoundingClientRect();
          const summary=document.querySelector('.portfolio-chart-metrics').getBoundingClientRect();
          return {up,down,offset:canvas._portfolioChartGeometry.offset,count:canvas._portfolioChartGeometry.entries.length,
            interval:state.portfolioChartData.interval,overflow:document.documentElement.scrollWidth>innerWidth,
            innerOverflow:article.scrollWidth>article.clientWidth+1,controlsOverlap:controls.bottom>summary.top+1,
            dialogFits:dialog.left>=0&&dialog.right<=innerWidth};
        });
        assert.ok(metrics.up>10&&metrics.down>10,label+': candle bodies must be visible in the price panel');
        assert.equal(metrics.overflow,false);assert.equal(metrics.innerOverflow,false);assert.equal(metrics.dialogFits,true);
        assert.equal(metrics.controlsOverlap,false,'Chart controls overlap the quote summary');
        cases.push({label,width,...metrics});
      };
      for(const [market,symbol,currency] of [['US','MU','USD'],['CN','600519.SS','CNY'],['HK','0700.HK','HKD'],['KR','005930.KS','KRW'],['KR','000660.KS','KRW']]){
        await page.evaluate(item=>openPortfolioChart(item,'intraday'),{market,symbol,currency,name:'[合成验收] '+symbol});
        await check(market+':'+symbol);assert.match(await page.locator('#portfolio-chart-interval').textContent(),/1 分钟/);
        if(market==='US'){
          const canvas=page.locator('#portfolio-chart-canvas'),box=await canvas.boundingBox();
          await page.mouse.move(box.x+box.width*.45,box.y+box.height*.4);
          await page.locator('#portfolio-chart-tooltip').waitFor({state:'visible'});
          assert.match(await page.locator('#portfolio-chart-tooltip').textContent(),/开.*高.*低.*收.*成交量.*MA5/s);
          const range=page.locator('#portfolio-chart-window');await range.fill('0');await range.dispatchEvent('input');
          assert.equal(await page.evaluate(()=>document.querySelector('#portfolio-chart-canvas')._portfolioChartGeometry.offset),0);
          await page.locator('#portfolio-chart-latest-window').click();
          assert.ok(await page.evaluate(()=>document.querySelector('#portfolio-chart-canvas')._portfolioChartGeometry.offset)>0);
          await page.locator('[data-chart-period="5d"]').click();await check('5-day-one-minute');
          fail=true;await page.evaluate(()=>loadPortfolioChart({silent:true}));
          assert.match(await page.locator('#portfolio-chart-note').textContent(),/保留上一份图表.*数据截至/);fail=false;
          await page.locator('[data-chart-mode="daily"]').click();await check('daily-retained');
          await page.locator('[data-chart-mode="weekly"]').click();await check('weekly-retained');
          await page.screenshot({path:path.join(out,'weekly-'+width+'.png')});
        }
        await page.locator('#portfolio-chart-dialog .close-dialog').click();
      }
      // Actual keyboard activation of the new topic/Korea entry buttons.
      if(!await page.locator('.nav-item[data-view-target="assets"]').isVisible())await page.locator('#nav-market summary').click();
      await page.locator('.nav-item[data-view-target="assets"]').click();
      await page.locator('#asset-price-gold .asset-chart-button').waitFor({state:'visible'});
      for(const key of Object.keys(assetNames)){
        const button=page.locator('#asset-price-'+key.toLowerCase()+' .asset-chart-button');await button.focus();await button.press('Enter');
        await check('asset:'+key);
        if(key==='GOLD')assert.match(await page.locator('#portfolio-chart-title-brief').textContent(),/不是.*现货/);
        if(key==='US5Y')assert.match(await page.locator('#portfolio-chart-latest').textContent(),/%/);
        if(key==='BTC')assert.equal(await page.locator('#portfolio-chart-periods button').count(),1);
        await page.screenshot({path:path.join(out,'minute-'+key.toLowerCase()+'-'+width+'.png')});
        await page.locator('#portfolio-chart-dialog .close-dialog').click();
      }
      if(!await page.locator('.nav-item[data-view-target="korea-stocks"]').isVisible())await page.locator('#nav-market summary').click();
      await page.locator('.nav-item[data-view-target="korea-stocks"]').click();
      await page.evaluate(()=>KOREA_STOCK_DEFINITIONS.forEach(def=>renderKoreaStockPrice({watchlist:[],movements:[],events:[]},def,null,{price:100,quote_time:'2026-09-03T08:00:00Z',source_url:'https://example.com/test'})));
      for(const key of ['samsung','hynix']){
        await page.locator('#kr-stock-price-'+key+' .asset-chart-button').click();await check('korea-button:'+key);
        await page.locator('#portfolio-chart-dialog .close-dialog').click();
      }
      await page.unrouteAll({behavior:'wait'});
      await page.close();
    }
    assert.deepEqual(errors,[]);
    console.log('PASS '+cases.length+' desktop minute/daily/weekly pixel + interaction cases at 1440px and 390px');
  }finally{
    fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({scope:'Headless Edge; disposable SQLite; synthetic responses, not live provider acceptance',cases,errors},null,2));
    if(browser)await browser.close();server.kill();if(server.exitCode===null)await new Promise(resolve=>server.once('exit',resolve));
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
