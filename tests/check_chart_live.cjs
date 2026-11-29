// Read-only smoke check against the running desktop app; no fixture prices or owner mutations.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const out = path.resolve(__dirname, '../output/qa/chart-recovery');

(async () => {
  fs.mkdirSync(out, {recursive:true});
  const browser = await chromium.launch({headless:true});
  const cases=[],errors=[];
  try {
    for (const [width,height] of [[1440,1000],[390,844]]) {
      const page=await browser.newPage({viewport:{width,height}});
      page.on('pageerror',error=>errors.push(error.message));
      await page.goto('http://127.0.0.1:8765/');
      await page.waitForFunction(()=>state.dashboard,{},{timeout:45000});
      assert.equal(await page.locator('.brand').getByText('公司与个人投资研究',{exact:true}).count(),0);
      await page.screenshot({path:path.join(out,`home-${width}.png`)});
      const targets=width===1440?[
        ['US','AAPL','苹果','USD','daily'],['US','AAPL','苹果','USD','weekly'],
        ['US','AAPL','苹果','USD','intraday'],['US','MSFT','微软','USD','intraday'],['US','SCO','SCO 原油反向 ETF','USD','intraday'],
        ['CN','600519.SS','贵州茅台','CNY','intraday'],
        ['HK','0700.HK','腾讯控股','HKD','intraday'],['KR','005930.KS','三星电子','KRW','intraday'],
        ['KR','000660.KS','SK 海力士','KRW','intraday'],
        ['ASSET','GOLD','黄金','USD','intraday'],['ASSET','BTC','Bitcoin','USD','intraday'],
        ['ASSET','OIL','WTI 原油','USD','intraday'],['ASSET','US5Y','五年期美债收益率','%','intraday'],
      ]:[['US','AAPL','苹果','USD','daily'],['US','AAPL','苹果','USD','intraday'],['ASSET','BTC','Bitcoin','USD','intraday']];
      for(const [market,symbol,name,currency,mode] of targets){
        const started=Date.now();
        const openingId=await page.evaluate(({item,mode})=>{openPortfolioChart(item,mode);return state.portfolioChartRequestId;},{item:{market,symbol,name,currency},mode});
        await page.waitForFunction(id=>state.portfolioChartRequestId>id&&!state.portfolioChartLoading,openingId,{timeout:45000});
        const result=await page.evaluate(()=>({
          data:!!state.portfolioChartData,source:state.portfolioChartData?.source,
          points:state.portfolioChartData?.stats?.points,currency:state.portfolioChartData?.currency,
          cutoff:state.portfolioChartData?.stats?.latest_timestamp,session:state.portfolioChartData?.session_status,
          retained:!!state.portfolioChartData?.retained_from_cache,
          status:document.querySelector('#portfolio-chart-status').textContent,
          statusVisible:!document.querySelector('#portfolio-chart-status').hidden,
          note:document.querySelector('#portfolio-chart-note').textContent,
          sourceVisible:!document.querySelector('#portfolio-chart-source').hidden,
          retryEnabled:!document.querySelector('#portfolio-chart-retry').disabled,
          open:document.querySelector('#portfolio-chart-dialog').open,
          innerOverflow:document.querySelector('#portfolio-chart-dialog article').scrollWidth>document.querySelector('#portfolio-chart-dialog article').clientWidth+1,
          controlsOverlap:document.querySelector('.portfolio-chart-controls').getBoundingClientRect().bottom>document.querySelector('.portfolio-chart-metrics').getBoundingClientRect().top+1,
        }));
        assert.equal(result.open,true);assert.equal(result.retryEnabled,true);assert.equal(result.sourceVisible,true);
        assert.equal(result.innerOverflow,false,'Chart content exceeds the dialog width');
        assert.equal(result.controlsOverlap,false,'Chart controls overlap the quote summary');
        if(result.data){
          assert.ok(result.points>0);
          assert.equal(result.statusVisible,false);
          await page.waitForFunction(()=>document.querySelector('#portfolio-chart-canvas')._portfolioChartGeometry?.data===state.portfolioChartData);
          const pixels=await page.evaluate(()=>{
            const canvas=document.querySelector('#portfolio-chart-canvas'),data=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
            let colored=0;for(let i=0;i<data.length;i+=4)if(data[i+3]&&Math.max(data[i],data[i+1],data[i+2])-Math.min(data[i],data[i+1],data[i+2])>30)colored++;
            return colored;
          });
          assert.ok(pixels>100,'Real candles are blank');
        }
        await page.screenshot({path:path.join(out,`${width}-${market}-${symbol.replace(/[^A-Za-z0-9]/g,'_')}-${mode}.png`)});
        cases.push({width,market,symbol,mode,seconds:(Date.now()-started)/1000,...result});
        console.log(JSON.stringify(cases.at(-1)));
        await page.locator('#portfolio-chart-dialog .close-dialog').click();
      }
      await page.close();
    }
  } finally {
    fs.writeFileSync(path.join(out,'live-report.json'),JSON.stringify({checkedAt:new Date().toISOString(),cases,errors},null,2));
    await browser.close();
  }
  assert.deepEqual(errors,[]);
  console.log(`LIVE ${cases.filter(row=>row.data).length}/${cases.length} charts; all failed reads expose retry and original-source links`);
})().catch(error=>{console.error(error);process.exitCode=1;});
