const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'src/quant_news_monitor/ui/app.js'), 'utf8');
const start = source.indexOf('const instrumentBriefs = new Map([');
const end = source.indexOf('\nlet companyBriefSignature', start);
if (start < 0 || end < 0) throw new Error('Desktop brief catalog boundary changed; inspect before syncing');
const context = vm.createContext({});
vm.runInContext(source.slice(start, end) + '\nthis.catalog = Object.fromEntries(instrumentBriefs);', context, {timeout: 1000});
const landscape = JSON.parse(fs.readFileSync(path.join(root, 'src/quant_news_monitor/company_landscape.json'), 'utf8'));
for (const company of landscape.companies) {
  const item = {name: company.name, alias: company.alias, entity: company.entity, ticker: company.ticker,
    text: '主营：' + company.business, source: company.sources[0] && company.sources[0].url || '', reviewedAt: landscape.reviewed_at};
  context.catalog['COMPANY:' + company.id] = item;
  if (company.entity === 'listed' && company.ticker && !context.catalog['US:' + company.ticker]) context.catalog['US:' + company.ticker] = item;
}
const destination = path.join(root, 'miniprogram/static');
fs.mkdirSync(destination, {recursive: true});
fs.writeFileSync(path.join(destination, 'instruments.js'), 'module.exports = ' + JSON.stringify(context.catalog, null, 2) + ';\n');
fs.copyFileSync(path.join(root, 'src/quant_news_monitor/ui/logo.png'), path.join(destination, 'logo.png'));
process.stdout.write(`Synced existing logo and ${Object.keys(context.catalog).length} public briefs; no user data copied.\n`);
