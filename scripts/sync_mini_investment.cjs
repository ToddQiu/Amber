const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'..');
fs.copyFileSync(path.join(root,'src/quant_news_monitor/ui/investment_core.js'),path.join(root,'miniprogram/services/investment_core.js'));
console.log('Synced shared investment calculations; no private plan data copied.');
