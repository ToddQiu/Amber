// Build-time public snapshots only. Never read the desktop database, config, or private research.
const fs = require('node:fs');
const path = require('node:path');
const {execFile} = require('node:child_process');
const {promisify} = require('node:util');
const {snapshot} = require('../miniprogram/services/direct');
const run = promisify(execFile);
const root = path.resolve(__dirname, '..');
const proxyIndex = process.argv.indexOf('--proxy');
const proxy = proxyIndex < 0 ? '' : process.argv[proxyIndex + 1];
if (proxy && !/^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/.test(proxy)) throw new Error('Use an existing local HTTP proxy only');
const python = path.join(root, '.venv', 'Scripts', 'python.exe');
const code = 'import sys,json,urllib.request; from datetime import datetime,timezone; ' +
  'op=urllib.request.build_opener(urllib.request.ProxyHandler({"https":sys.argv[2]})) if sys.argv[2] else urllib.request.build_opener(); ' +
  'r=op.open(urllib.request.Request(sys.argv[1],headers={"Accept":"text/csv" if "fredgraph.csv" in sys.argv[1] else "application/json","User-Agent":"SignalDesk/0.3 (+public research)"}),timeout=12); ' +
  'raw=r.read(600001); assert len(raw)<=600000; text=raw.decode("utf-8-sig"); ' +
  'print(json.dumps({"data":text if "fredgraph.csv" in sys.argv[1] else json.loads(text),"fetchedAt":datetime.now(timezone.utc).isoformat()},ensure_ascii=False))';
const requests = new Map();
async function request(url) {
  if (!requests.has(url)) requests.set(url, run(python, ['-X', 'utf8', '-c', code, url, proxy || ''],
    {windowsHide: true, timeout: 16000, maxBuffer: 1200000}).then(result => JSON.parse(result.stdout))
    .catch(() => { throw new Error('公开来源请求失败'); }));
  return requests.get(url);
}
(async () => {
  const publicData = {};
  for (const view of ['overview', 'market', 'research']) publicData[view] = await snapshot(view, request);
  if (!publicData.overview.data.news.length) throw new Error('No real public news: previous bootstrap is unchanged');
  if (!publicData.market.data.assets.some(row => typeof row.price === 'number')) throw new Error('No real quotes: previous bootstrap is unchanged');
  const source = 'module.exports = ' + JSON.stringify(publicData, null, 2) + ';\n';
  if (Buffer.byteLength(source) > 350000) throw new Error('Bootstrap is too large');
  const destination = path.join(root, 'miniprogram/static/bootstrap.js');
  fs.writeFileSync(destination + '.tmp', source, 'utf8');
  fs.renameSync(destination + '.tmp', destination);
  console.log(JSON.stringify({news: publicData.overview.data.news.length, quoteTimes: publicData.market.data.assets.map(row =>
    ({key: row.key, time: row.price_time || null, status: row.quote_status})), research: publicData.research.data.total,
    warnings: publicData.market.warning, scope: 'Real public-source bootstrap, not live-update or phone acceptance proof'}, null, 2));
})().catch(error => { console.error(error.message); process.exitCode = 1; });
