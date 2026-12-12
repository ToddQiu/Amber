const fs=require('node:fs'),path=require('node:path');
const root=path.resolve(__dirname,'..');
const profiles=JSON.parse(fs.readFileSync(path.join(root,'src/quant_news_monitor/security_products.json'),'utf8'));
fs.writeFileSync(path.join(root,'miniprogram/static/security_products.js'),'module.exports='+JSON.stringify(profiles)+';\n');
fs.copyFileSync(path.join(root,'src/quant_news_monitor/ui/portfolio_research_core.js'),path.join(root,'miniprogram/services/portfolio_research_core.js'));
console.log('Synced public product metadata and shared classification logic; no portfolio records.');
