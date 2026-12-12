const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');
const {icons} = require('lucide');

(async () => {
  const root = path.resolve(__dirname, '..');
  const destination = path.join(root, 'miniprogram/static');
  fs.mkdirSync(destination, {recursive: true});
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 32, height: 32}, deviceScaleFactor: 2});
    const names = {overview: 'LayoutDashboard', portfolio: 'Wallet', market: 'ChartNoAxesCombined', research: 'NotebookPen', settings: 'Settings', refresh: 'RefreshCw', favorite: 'Star', share: 'Share2', download:'Download', 'arrow-left':'ArrowLeft', 'arrow-right':'ArrowRight', trash:'Trash2'};
    for (const [file, name] of Object.entries(names)) {
      const icon = icons[name];
      if (!icon) throw new Error('Missing Lucide icon ' + name);
      for (const [state, color] of Object.entries({default: '#616977', selected: '#285bb1'})) {
        const children = icon.map(([tag, attributes]) => `<${tag} ${Object.entries(attributes).map(([key, value]) => `${key}="${value}"`).join(' ')}/>`).join('');
        await page.setContent(`<style>html,body{margin:0;background:transparent}svg{display:block}</style><svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${children}</svg>`);
        await page.screenshot({path: path.join(destination, `${file}-${state}.png`), omitBackground: true});
      }
    }
    const license = path.join(path.dirname(require.resolve('lucide/package.json')), 'LICENSE');
    fs.copyFileSync(license, path.join(root, 'docs/wechat-release/LUCIDE-LICENSE'));
    process.stdout.write('Rendered 24 Lucide PNG icons; existing product logo unchanged.\n');
  } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
