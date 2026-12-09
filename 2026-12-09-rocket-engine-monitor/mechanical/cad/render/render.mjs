// Render the REMS enclosure glTF scenes to PNG with three.js in headless Chromium.
//   node render.mjs            (run from mechanical/cad/render, after build.py)
// three.js 0.170.0 is vendored in ./vendor (MIT), so this works offline.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
let playwright;
try { playwright = require('playwright'); }
catch { playwright = require(path.join(process.env.NODE_GLOBAL || '/opt/node22/lib/node_modules', 'playwright')); }

const HERE = path.dirname(fileURLToPath(import.meta.url));
const MECH = path.resolve(HERE, '..', '..');
const OUTDIR = path.join(MECH, 'renders');
fs.mkdirSync(OUTDIR, { recursive: true });

const VIEWS = [
  { name: 'assembly_iso', scene: 'assembly.glb', dir: [0.85, -1.25, 0.95], zoom: 0.95, edges: true },
  { name: 'assembly_iso_rear', scene: 'assembly.glb', dir: [-0.9, 1.2, 0.85], zoom: 0.95, edges: true },
  { name: 'exploded', scene: 'exploded.glb', dir: [1.0, -1.15, 0.75], zoom: 0.74, edges: true, height: 1200 },
  { name: 'front_panel_closeup', scene: 'assembly.glb', dir: [0.18, -1.0, 0.32], zoom: 0.55, edges: true,
    target: [52, -12, 16], radius: 70 },
  { name: 'rear_panel', scene: 'assembly.glb', dir: [-0.22, 1.0, 0.35], zoom: 0.6, edges: true,
    target: [50, 88, 16], radius: 70 },
  { name: 'lid_top', scene: 'assembly.glb', dir: [0.0, -0.35, 1.0], zoom: 0.72, edges: true,
    target: [50, 38, 30], radius: 75 },
  { name: 'interior_lid_off', scene: 'assembly.glb', dir: [0.55, -0.9, 1.1], zoom: 0.85, edges: true,
    hide: ['lid', 'ack_plunger', 'light_pipe', 'lid_screw', 'display_'] },
  { name: 'sensor_mounts', scene: 'accessories.glb', dir: [0.9, -1.2, 0.9], zoom: 0.9, edges: true },
];

const server = http.createServer((req, res) => {
  const u = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const f = path.join(MECH, u);
  if (!f.startsWith(MECH) || !fs.existsSync(f)) { res.writeHead(404); res.end(); return; }
  const ext = path.extname(f);
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.glb': 'model/gltf-binary' };
  res.writeHead(200, { 'Content-Type': types[ext] || 'application/octet-stream' });
  fs.createReadStream(f).pipe(res);
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const port = server.address().port;

const only = process.argv.slice(2);
const browser = await playwright.chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
for (const v of VIEWS) {
  if (only.length && !only.includes(v.name)) continue;
  const spec = { width: 1600, height: 1000, fov: 28, ...v, scene: `/out/gltf/${v.scene}` };
  const page = await browser.newPage({ viewport: { width: spec.width, height: spec.height } });
  page.on('console', (m) => { if (m.type() === 'error') console.log('  console:', m.text()); });
  const url = `http://127.0.0.1:${port}/cad/render/viewer.html?spec=${encodeURIComponent(JSON.stringify(spec))}`;
  await page.goto(url);
  await page.waitForFunction(() => window.__done || window.__error, null, { timeout: 300000 });
  const err = await page.evaluate(() => window.__error);
  if (err) { console.log(`${v.name}: ERROR ${err}`); await page.close(); continue; }
  const out = path.join(OUTDIR, `${v.name}.png`);
  await page.screenshot({ path: out });
  console.log(`wrote ${path.relative(MECH, out)}`);
  await page.close();
}
await browser.close();
server.close();
