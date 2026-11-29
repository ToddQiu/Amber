const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const reference = require(path.join(root, 'miniprogram/static/research_reference'));
const rows = reference.earnings.items.map(row => ({market: row.market, symbol: row.symbol, name: row.name,
  currency: 'USD', exchange: row.exchange, sector: row.sector, industry: row.industry, source: 'TradingView public directory',
  as_of: reference.earnings.collected_at, source_url: row.sources?.[0]?.url}));
fs.writeFileSync(path.join(root, 'src/quant_news_monitor/security_directory.json'), JSON.stringify(rows));
console.log(`Exported ${rows.length} public security identities; no portfolio data.`);
