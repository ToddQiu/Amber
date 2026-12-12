const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const source = path.join(root, '.qa-runtime/xlsx/node_modules/xlsx');
if (JSON.parse(fs.readFileSync(path.join(source, 'package.json'), 'utf8')).version !== '0.20.3')
  throw new Error('Review the SheetJS version before updating the bundle');
fs.copyFileSync(path.join(source, 'dist/xlsx.mini.min.js'), path.join(root, 'miniprogram/vendor/xlsx.mini.min.js'));
fs.copyFileSync(path.join(source, 'LICENSE'), path.join(root, 'miniprogram/vendor/SHEETJS-LICENSE'));
console.log('Vendored SheetJS CE 0.20.3 XLSX build with Apache-2.0 license.');
