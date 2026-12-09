// Render every SVG in this folder to a PNG at 2x with headless Chromium.
// Usage, from the repository root: node docs/architecture/render_png.js
// Playwright is resolved from the global node_modules when it is not local.
const path = require('path');
const fs = require('fs');
let pw;
try { pw = require('playwright'); } catch (e) {
  const { execSync } = require('child_process');
  const root = execSync('npm root -g').toString().trim();
  pw = require(path.join(root, 'playwright'));
}
(async () => {
  const dir = __dirname;
  const files = fs.readdirSync(dir).filter((f) => f.endsWith('.svg')).sort();
  const browser = await pw.chromium.launch();
  for (const f of files) {
    const svg = fs.readFileSync(path.join(dir, f), 'utf8');
    const m = svg.match(/<svg[^>]*width="(\d+)"[^>]*height="(\d+)"/);
    const w = parseInt(m[1], 10);
    const h = parseInt(m[2], 10);
    const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
    await page.setContent('<html><body style="margin:0">' + svg + '</body></html>');
    await page.evaluate(() => document.fonts.ready);
    const out = path.join(dir, f.replace(/\.svg$/, '.png'));
    await page.screenshot({ path: out, clip: { x: 0, y: 0, width: w, height: h } });
    await page.close();
    console.log('wrote', path.relative(process.cwd(), out));
  }
  await browser.close();
})();
