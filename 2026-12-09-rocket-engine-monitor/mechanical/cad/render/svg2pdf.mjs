// Combine the drawing SVGs into one A3 landscape PDF with headless Chromium.
//   node svg2pdf.mjs [--png DIR]     (run after drawings.py)
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require('playwright'); }
catch { playwright = require(path.join(process.env.NODE_GLOBAL || '/opt/node22/lib/node_modules', 'playwright')); }

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DRW = path.resolve(HERE, '..', '..', 'drawings');
const svgs = fs.readdirSync(DRW).filter((f) => f.endsWith('.svg')).sort();
const pngDir = process.argv.includes('--png') ? process.argv[process.argv.indexOf('--png') + 1] : null;

const pages = svgs.map((f) => {
  const s = fs.readFileSync(path.join(DRW, f), 'utf8').replace(/^<\?xml[^>]*>/, '');
  return `<div class="pg">${s.replace(/width="420mm" height="297mm"/, 'width="420mm" height="297mm" style="display:block"')}</div>`;
}).join('\n');
const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@page { size: 420mm 297mm; margin: 0; }
html, body { margin: 0; padding: 0; }
.pg { width: 420mm; height: 297mm; page-break-after: always; overflow: hidden; }
.pg:last-child { page-break-after: auto; }
</style></head><body>${pages}</body></html>`;

const browser = await playwright.chromium.launch();
const page = await browser.newPage();
await page.setContent(html, { waitUntil: 'load' });
const out = path.join(DRW, 'REMS-MECH_drawings_revA.pdf');
await page.pdf({ path: out, width: '420mm', height: '297mm', printBackground: true, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
console.log('wrote', path.relative(path.resolve(DRW, '..'), out), `(${svgs.length} sheets)`);
if (pngDir) {
  fs.mkdirSync(pngDir, { recursive: true });
  for (const f of svgs) {
    const p = await browser.newPage({ viewport: { width: 1588, height: 1123 }, deviceScaleFactor: 1.5 });
    await p.goto('file://' + path.join(DRW, f));
    await p.screenshot({ path: path.join(pngDir, f.replace('.svg', '.png')) });
    await p.close();
  }
  console.log('previews in', pngDir);
}
await browser.close();
