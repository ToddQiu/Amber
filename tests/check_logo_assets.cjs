const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const ui = path.resolve('src/quant_news_monitor/ui');
const sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256];
const build = process.argv.includes('--build');

(async () => {
  const svg = fs.readFileSync(path.join(ui, 'logo.svg'), 'utf8');
  const source = `data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}`;
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  try {
    const page = await browser.newPage({deviceScaleFactor: 1});
    const frames = [];
    for (const size of [...sizes, 512]) {
      await page.setViewportSize({width: size, height: size});
      await page.setContent(`<style>html,body{margin:0;background:transparent;overflow:hidden}img{display:block;width:${size}px;height:${size}px}</style><img src="${source}" alt="">`);
      await page.locator('img').evaluate(image => image.decode());
      const pixels = await page.evaluate(size => {
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = size;
        const context = canvas.getContext('2d');
        context.drawImage(document.querySelector('img'), 0, 0, size, size);
        const data = context.getImageData(0, 0, size, size).data;
        let white = 0, blue = 0;
        for (let index = 0; index < data.length; index += 4) {
          if (data[index + 3] < 200) continue;
          if (data[index] > 210 && data[index + 1] > 210 && data[index + 2] > 210) white++;
          if (data[index + 2] > 170 && data[index] < 130 && data[index + 1] < 170) blue++;
        }
        return {white, blue, cornerAlpha: data[3]};
      }, size);
      assert.ok(pixels.white > size * size * .05, `white mark is missing at ${size}px: ${JSON.stringify(pixels)}`);
      assert.ok(pixels.blue > size * size * .4, `blue background is missing at ${size}px`);
      assert.equal(pixels.cornerAlpha, 0, 'outside corners must stay transparent');
      const png = await page.screenshot({omitBackground: true});
      if (size === 512) {
        if (build) fs.writeFileSync(path.join(ui, 'logo.png'), png);
      } else frames.push(png);
    }
    // Windows supports PNG frames in ICO containers; render every size from SVG.
    const header = Buffer.alloc(6 + sizes.length * 16);
    header.writeUInt16LE(1, 2);
    header.writeUInt16LE(sizes.length, 4);
    let offset = header.length;
    frames.forEach((png, index) => {
      const entry = 6 + index * 16;
      header[entry] = header[entry + 1] = sizes[index] === 256 ? 0 : sizes[index];
      header.writeUInt16LE(1, entry + 4);
      header.writeUInt16LE(32, entry + 6);
      header.writeUInt32LE(png.length, entry + 8);
      header.writeUInt32LE(offset, entry + 12);
      offset += png.length;
    });
    const expected = Buffer.concat([header, ...frames]);
    if (build) {
      fs.writeFileSync(path.join(ui, 'logo.ico'), expected);
      fs.writeFileSync(path.join(ui, 'logo-signal-v3.ico'), expected);
    }
    const actual = fs.readFileSync(path.join(ui, 'logo.ico'));
    assert.deepEqual(actual, expected, 'ICO must contain the latest rendered logo');
    assert.deepEqual(fs.readFileSync(path.join(ui, 'logo-signal-v3.ico')), actual);
    sizes.forEach((size, index) => {
      const entry = 6 + index * 16;
      const start = actual.readUInt32LE(entry + 12), length = actual.readUInt32LE(entry + 8);
      assert.equal(actual.readUInt32BE(start), 0x89504e47, 'ICO frame must be PNG');
      assert.equal(actual.readUInt32BE(start + 16), size);
      assert.equal(actual.readUInt32BE(start + 20), size);
      assert.ok(start + length <= actual.length);
    });
    const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
    assert.ok(!html.includes('q-blue-1'));
    assert.match(html, /href="\/logo\.svg\?v=signal-v3-20261004"/);
    fs.mkdirSync(path.resolve('data'), {recursive: true});
    fs.writeFileSync(path.resolve('data/logo-preview-v3.png'), frames[sizes.indexOf(128)]);
    if (process.argv.includes('--live')) {
      const live = await browser.newPage({viewport: {width: 1440, height: 1000}});
      const errors = [];
      live.on('pageerror', error => errors.push(error.message));
      await live.goto('http://127.0.0.1:8765/');
      const brand = live.getByRole('img', {name: 'STock', exact: true});
      assert.ok(await brand.isVisible());
      assert.equal(await brand.evaluate(node => node.getBoundingClientRect().width), 64);
      for (const route of ['/logo.svg?v=signal-v3-20261004', '/favicon.ico?v=signal-v3-20261004']) {
        const response = await live.request.get(`http://127.0.0.1:8765${route}`);
        assert.equal(response.status(), 200);
        assert.equal(response.headers()['content-type'], 'image/svg+xml');
        assert.equal((await response.body()).toString('utf8'), svg);
      }
      await live.locator('.brand').screenshot({path: path.resolve('data/logo-live-sidebar-v3.png')});
      await live.setViewportSize({width: 390, height: 844});
      assert.equal(await live.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      assert.deepEqual(errors, []);
      console.log('PASS: live 36px sidebar, current favicon bytes, cache revision, mobile layout and no JavaScript errors');
    }
    console.log(`PASS: ${sizes.length + 1} raster sizes, nonblank white/blue mark, transparent corners, multi-size ICO and cache-busted UI references`);
  } finally {
    await browser.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
