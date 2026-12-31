const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ui = path.resolve('src/quant_news_monitor/ui');
const sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256];

function pngSize(buffer) {
  assert.equal(buffer.readUInt32BE(0), 0x89504e47, 'expected PNG');
  return {width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20)};
}

const png = fs.readFileSync(path.join(ui, 'logo.png'));
assert.deepEqual(pngSize(png), {width: 512, height: 512});
const svg = fs.readFileSync(path.join(ui, 'logo.svg'), 'utf8');
assert.match(svg, /aria-label="STock"/);
assert.match(svg, /data:image\/png;base64,/);
assert.equal(fs.readFileSync(path.resolve('docs/logo.svg'), 'utf8'), svg);

const ico = fs.readFileSync(path.join(ui, 'logo.ico'));
assert.equal(ico.readUInt16LE(2), 1);
assert.equal(ico.readUInt16LE(4), sizes.length);
assert.deepEqual(fs.readFileSync(path.join(ui, 'logo-signal-v3.ico')), ico);
const seen = new Set();
for (let index = 0; index < sizes.length; index++) {
  const entry = 6 + index * 16;
  const size = ico[entry] === 0 ? 256 : ico[entry];
  seen.add(size);
  const start = ico.readUInt32LE(entry + 12);
  const length = ico.readUInt32LE(entry + 8);
  assert.ok(start + length <= ico.length);
  const frame = ico.subarray(start, start + length);
  if (frame.readUInt32BE(0) === 0x89504e47) assert.deepEqual(pngSize(frame), {width: size, height: size});
}
assert.deepEqual([...seen].sort((a, b) => a - b), sizes);

const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
assert.match(html, /href="\/logo\.svg\?v=ribbon-20261231"/);
assert.match(html, /<img class="brand" src="\/logo\.svg\?v=ribbon-20261231" alt="STock"/);
console.log('PASS: ribbon logo PNG, multi-size ICO, SVG wrapper and cache-busted UI references');
