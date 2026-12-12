const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../src/quant_news_monitor/ui/portfolio_research_core');
test('ETF and ETN metadata cannot masquerade as company sector coverage',()=>{
 const positions=[{market:'US',symbol:'MP',asset_type:'stock',sector:'Non-Energy Minerals',value:30},{market:'US',symbol:'BUG',asset_type:'etf',sector:'Miscellaneous',value:40},{market:'US',symbol:'GDXU',asset_type:'etn',sector:'Finance',value:30}];
 const result=C.portfolio(positions,{cash_base:0,sector_limit:35},{},[{target:'US:BUG',sector:'Technology Services'}]);
 assert.equal(result.coverage.sector,30);
 assert.equal(result.coverage.unknownValue,70);
 assert.equal(result.sector.find(r=>r.name==='基金/ETN（待穿透）').value,70);
 assert.ok(!result.alerts.some(r=>r.includes('行业上限')));
 assert.equal(C.lookthrough(positions,{}).unknown.length,2);
});
test('classification evidence is explicit and missing remains missing',()=>{
 const rows=C.classificationRows([{market:'US',symbol:'MP',asset_type:'stock',sector:'Non-Energy Minerals',industry:'Other Metals/Minerals'},{market:'US',symbol:'GDXU',asset_type:'etn',investment_focus:'金矿股，每日3倍',product_source:'Issuer',product_source_url:'https://example.com/',product_as_of:'2026-10-23'},{market:'US',symbol:'ZZZZ'}]);
 assert.match(rows[0].description,/非能源矿产/);
 assert.equal(rows[1].type,'ETN');assert.equal(rows[1].source,'Issuer');assert.match(rows[1].note,/不等于/);
 assert.equal(rows[2].description,'行业资料暂未取得');
});
test('mini automatically fetches only symbols, uses cached metadata and preserves failed lookups',async()=>{
 const storage=new Map();global.wx={getStorageSync:k=>storage.get(k),setStorageSync:(k,v)=>storage.set(k,structuredClone(v))};
 const apiPath=require.resolve('../legacy/miniprogram/services/api'),old=require.cache[apiPath];let calls=0;
 require.cache[apiPath]={id:apiPath,filename:apiPath,loaded:true,exports:{readSource:async(url,ttl,options)=>{
   calls++;assert.ok(!JSON.stringify(options).includes('quantity'));
   if(calls>1)throw new Error('offline');
   return {fetchedAt:new Date().toISOString(),data:{data:[{s:'NYSE:MP',d:['MP','MP Materials','Non-Energy Minerals','Other Metals/Minerals','stock','USD']}]}};
 }}};
 try{
   const service=require('../legacy/miniprogram/services/securities');
   assert.equal(service.cached('US','GDXU').asset_type,'etn');
   await service.refreshProfiles([{market:'US',symbol:'MP',quantity:999}]);
   await service.refreshProfiles([{market:'US',symbol:'MP'}]);assert.equal(calls,1);
   assert.equal(service.cached('US','MP').sector,'Non-Energy Minerals');
   await service.refreshProfiles([{market:'US',symbol:'HOOD'}]);
   const hood=service.cached('US','HOOD');assert.equal(hood.sector,'Finance');assert.ok(hood.classification_error);
   await service.refreshProfiles([{market:'US',symbol:'HOOD'}]);assert.equal(calls,2);
 }finally{if(old)require.cache[apiPath]=old;else delete require.cache[apiPath];delete global.wx;}
});
