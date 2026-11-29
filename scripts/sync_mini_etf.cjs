// Reuse desktop ETF math and dated issuer notes without maintaining a second implementation.
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'src/quant_news_monitor/ui/research.js'), 'utf8');
const start = source.indexOf('const etfCatalog = {');
const end = source.indexOf('\nfunction etfTable(', start);
if (start < 0 || end < 0) throw new Error('Desktop ETF helper boundary changed');
const content = source.slice(start, end).replace(/Object\.hasOwn\(([^,]+),([^\)]+)\)/g, 'Object.prototype.hasOwnProperty.call($1,$2)');
fs.writeFileSync(path.join(root, 'miniprogram/services/etf.js'), '// Generated from desktop research.js by sync_mini_etf.cjs.\n' + content +
  '\nmodule.exports = {etfCatalog, etfSymbols, etfTypes, etfStatistics, etfOverlap, etfCompareRows, etfFilteredHoldings, etfWeight, parseEtfSelection, etfMeta, etfMarketAnalysis, etfAnalysis};\n');
console.log('Synced desktop ETF calculations and four issuer reference notes.');
