// Vendor the tested CSV parser; development dependencies stay outside the public package.
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const source = path.join(root, '.qa-runtime/csv/node_modules/papaparse');
const destination = path.join(root, 'miniprogram/vendor');
const version = JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8')).version;
if (version !== '5.7.0') throw new Error('Review CSV parser version before changing the public bundle');
fs.mkdirSync(destination, {recursive: true});
for (const file of ['papaparse.min.js', 'LICENSE']) fs.copyFileSync(path.join(source, file), path.join(destination, file));
console.log('Vendored Papa Parse ' + version + ' with MIT license.');
