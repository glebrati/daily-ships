// screenshot.mjs : load the console in headless Chromium, replay the demo
// recording at 10x, stop at defined states and save screenshots
// (1600x1000 CSS px, deviceScaleFactor 2) to dashboard/screenshots/.
//
// Fails (exit code 1) on any page console error, page exception, failed
// request or HTTP error, or when an expected state is not reached.
//
//   node dashboard/tools/screenshot.mjs
//   node dashboard/tools/screenshot.mjs --recording recordings/sil_faults_demo.rems --prefix sil_ --expect-clean
// Another recording than the demo gets a shorter generic tour.
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { mkdirSync, existsSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const DASH = fileURLToPath(new URL('..', import.meta.url));
const OUT = path.join(DASH, 'screenshots');
const args = process.argv.slice(2);
const opt = (name, def) => {
  const i = args.indexOf(name);
  return i >= 0 ? args[i + 1] : def;
};
const RECORDING = opt('--recording', 'recordings/demo_faults.rems');
const PREFIX = opt('--prefix', '');
const CAPTURE = RECORDING !== 'recordings/demo_faults.rems';
const problems = [];
const shots = [];

function startBridge() {
  return new Promise((resolve, reject) => {
    const p = spawn('python3', [path.join(DASH, 'bridge', 'bridge.py'), '--port', '0'], { stdio: ['ignore', 'pipe', 'inherit'] });
    let buf = '';
    p.stdout.on('data', (d) => {
      buf += d.toString();
      const m = buf.match(/http:\/\/([\d.]+):(\d+)\//);
      if (m) resolve({ proc: p, base: `http://${m[1]}:${m[2]}` });
    });
    p.on('exit', (code) => reject(new Error('bridge exited ' + code)));
    setTimeout(() => reject(new Error('bridge did not start')), 10000);
  });
}

function watch(page, tag) {
  page.on('console', (m) => {
    if (m.type() === 'error') problems.push(`[${tag}] console error: ${m.text()}`);
  });
  page.on('pageerror', (e) => problems.push(`[${tag}] page error: ${e.message}`));
  page.on('requestfailed', (r) => problems.push(`[${tag}] request failed: ${r.url()} ${r.failure()?.errorText}`));
  page.on('response', (r) => {
    if (r.status() >= 400) problems.push(`[${tag}] HTTP ${r.status()} ${r.url()}`);
  });
}

const devSec = (page) => page.evaluate(() => {
  const s = window.remsConsole.store;
  return s.devMs === null ? 0 : (s.devMs - s.firstDevMs) / 1000;
});

async function playUntil(page, fnSrc, arg, label, timeout = 30000) {
  await page.evaluate(() => window.remsConsole.state.replay.play());
  try {
    await page.waitForFunction(fnSrc, arg, { polling: 'raf', timeout });
  } catch {
    throw new Error(`state not reached: ${label} (device t ${await devSec(page)} s)`);
  }
  await page.evaluate(() => window.remsConsole.state.replay.pause());
  await page.waitForTimeout(450); // a few render frames
}

async function shot(page, name, note) {
  const file = path.join(OUT, `${PREFIX}${name}.png`);
  // transient toasts would cover content that the shot is meant to show
  await page.evaluate(() => document.getElementById('toasts')?.replaceChildren());
  await page.screenshot({ path: file });
  shots.push(`${path.basename(file)}  ${note}  (device t ${(await devSec(page)).toFixed(2)} s)`);
}

async function demoTour(page) {
  // 1. nominal: test run under way, every channel inside its limits
  await playUntil(page, () => {
    const s = window.remsConsole.store;
    return s.devMs !== null && s.devMs - s.firstDevMs >= 20500;
  }, null, 'nominal at 20.5 s');
  const nominal = await page.evaluate(() => window.remsConsole.store.tlm.master);
  if (nominal !== 0) problems.push(`nominal screenshot: master is ${nominal}, expected NORMAL`);
  await shot(page, '01_nominal', 'MONITOR, run in progress, master NORMAL');

  // 2. first WARNING (TC1 above 200 degC), unacknowledged
  await playUntil(page, () => window.remsConsole.store.tlm?.master === 2, null, 'master WARNING');
  const cls = await page.getAttribute('#master', 'class');
  if (!/st-warning/.test(cls) || !/unack/.test(cls)) problems.push('annunciator not in unacknowledged warning state: ' + cls);
  await page.mouse.move(820, 560); // hover crosshair on the temperature chart
  await page.waitForTimeout(200);
  await shot(page, '02_warning', 'MONITOR, TC1 warning latched, master WARNING unacknowledged, chart hover');
  await page.mouse.move(5, 995);

  // keyboard master ACK (replay is read only: console side acknowledge)
  await page.keyboard.press('a');
  await page.waitForTimeout(250);
  const after = await page.getAttribute('#master', 'class');
  if (/unack/.test(after)) problems.push('key A did not acknowledge the master warning');

  // 3. faults: excitation overcurrent and TC2 open
  await playUntil(page, () => {
    const s = window.remsConsole.store;
    return s.devMs - s.firstDevMs >= 60000 && (s.tlm.fault_mask & (1 << 8));
  }, null, 'EXC_OC active at 60 s');
  await shot(page, '03_faults_monitor', 'MONITOR, EXC_OC and TC2_OPEN active, invalid channels shown as ----');
  // the same state on the routed board: affected blocks, then the excitation switch in detail
  await page.evaluate(() => window.remsConsole.showPage('board'));
  await page.waitForTimeout(400);
  const exc = await page.getAttribute('.bv-syn g[data-blk="exc"]', 'class');
  if (!/st-(caution|warning)/.test(exc || '')) problems.push('BOARD: excitation block not flagged during EXC_OC: ' + exc);
  const overflow = await page.evaluate(() => {
    const out = [];
    for (const g of document.querySelectorAll('.bv-syn g.nd')) {
      const box = g.querySelector('rect').getBBox();
      for (const t of g.querySelectorAll('text')) {
        const bb = t.getBBox();
        if (bb.width && (bb.x < box.x + 3 || bb.x + bb.width > box.x + box.width - 3)) out.push(`${g.dataset.blk || g.dataset.ext}: ${t.textContent}`);
      }
      const nm = g.querySelector('.nd-name');
      const rf = g.querySelector('.nd-ref');
      if (nm && rf && rf.textContent && nm.getBBox().x + nm.getBBox().width + 6 > rf.getBBox().x) out.push(`${g.dataset.blk}: name and reference collide`);
    }
    return out;
  });
  if (overflow.length) problems.push('BOARD synoptic text outside its box: ' + overflow.join('; '));
  await shot(page, '12_board_faults', 'BOARD page, synoptic: EXC_OC and TC2_OPEN, VEXC line down, affected blocks marked');
  await page.click('.bv-syn g[data-blk="exc"]');
  await page.waitForTimeout(400);
  await shot(page, '13_board_exc', 'BOARD page, excitation switch selected: values, fault bits, parts, connected lines');
  await page.click('.bv-views button:last-child');
  await page.waitForTimeout(400);
  await shot(page, '14_board_pcb', 'BOARD page, PCB view of the same selection: excitation nets highlighted on the copper');
  await page.click('.bv-views button:first-child');
  await page.click('.bv-syn g[data-blk="exc"]');
  await page.evaluate(() => window.remsConsole.showPage('faults'));
  await page.waitForTimeout(400);
  await shot(page, '04_faults_panel', 'FAULTS & ALARMS page, 26 fault bits and alarm history');

  // 4. config panel with the TC1 editor open (RECORD mode: SET_CAL refused)
  await page.evaluate(() => window.remsConsole.showPage('config'));
  await page.click('#config tbody tr:nth-child(1)');
  await page.waitForTimeout(300);
  await shot(page, '05_config', 'CONFIG page, GET_CONFIG table, TC1 limit editor');

  // 5. run to the end, then the 2 min window, event log, health, commands
  await page.evaluate(() => window.remsConsole.showPage('monitor'));
  await playUntil(page, () => window.remsConsole.state.replay.ended, null, 'end of replay', 60000);
  await page.click('#win-seg button[data-win="120"]');
  await page.waitForTimeout(500);
  await shot(page, '06_monitor_2min', 'MONITOR, end of replay, 2 min window');
  await page.evaluate(() => window.remsConsole.showPage('events'));
  await page.waitForTimeout(300);
  await shot(page, '07_events', 'EVENT LOG page, all severities');
  await page.evaluate(() => window.remsConsole.showPage('system'));
  await page.waitForTimeout(300);
  await shot(page, '08_system', 'SYSTEM HEALTH page');
  await page.evaluate(() => window.remsConsole.showPage('command'));
  await page.waitForTimeout(300);
  await shot(page, '09_commands', 'COMMANDS page (disabled: replay is read only)');
}

// Any other capture (for example a SIL run): one shot at the first warning,
// then the end state on the monitor, faults and event pages.
async function captureTour(page) {
  try {
    await playUntil(page, () => window.remsConsole.store.tlm?.master === 2, null, 'first WARNING', 60000);
    await shot(page, '01_first_warning', 'MONITOR at the first master WARNING');
  } catch (e) {
    console.log('note: ' + e.message);
  }
  await playUntil(page, () => window.remsConsole.state.replay.ended, null, 'end of replay', 120000);
  await page.click('#win-seg button[data-win="120"]');
  await page.waitForTimeout(500);
  await shot(page, '02_end_2min', 'MONITOR, end of capture, 2 min window');
  for (const [pg, name] of [['faults', '03_faults'], ['events', '04_events'], ['system', '05_system']]) {
    await page.evaluate((x) => window.remsConsole.showPage(x), pg);
    await page.waitForTimeout(300);
    await shot(page, name, pg.toUpperCase() + ' page at the end of the capture');
  }
  const errors = await page.evaluate(() => window.remsConsole.link.deframer.errors);
  if (args.includes('--expect-clean') && errors) problems.push(`${RECORDING}: ${errors} decoder errors, expected none`);
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  if (!existsSync(path.join(DASH, RECORDING))) throw new Error('missing ' + RECORDING);
  const { proc, base } = await startBridge();
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2 });
    const page = await ctx.newPage();
    watch(page, 'console');
    await page.goto(`${base}/index.html?replay=${encodeURIComponent(RECORDING)}&speed=10`);
    await page.waitForFunction(() => window.remsConsole && window.remsConsole.state.replay);

    if (CAPTURE) await captureTour(page);
    else await demoTour(page);

    const stats = await page.evaluate(() => {
      const { store, link } = window.remsConsole;
      return { frames: link.deframer.stats.frames, errors: link.deframer.errors, events: store.events.length, alarms: store.alarms.length, seqLost: store.seqLost };
    });
    console.log('decoded:', JSON.stringify(stats));

    // rendered text of every page: prose style and monitoring only controls
    const ui = await page.evaluate(() => {
      const text = document.body.textContent + '\n' + [...document.querySelectorAll('[title]')].map((e) => e.title).join('\n');
      const buttons = [...document.querySelectorAll('button')].map((b) => (b.textContent + ' ' + b.title).trim());
      return { text, buttons };
    });
    const dash = ui.text.match(/.{0,30}(?:[\u2013\u2014]|\S - \S).{0,30}/);
    if (dash) problems.push('UI text uses a dash as punctuation: ' + dash[0]);
    const ctl = /\b(ignit\w*|valves?|propellants?|pressuri[sz]\w*|arm|fire|launch|abort|purge|vent)\b/i;
    const bad = ui.buttons.filter((b) => ctl.test(b));
    if (bad.length) problems.push('control like button labels: ' + bad.join(', '));
    console.log(`UI checks: ${ui.buttons.length} buttons, ${ui.text.length} characters of page text`);

    // 6. prefers-reduced-motion: no blinking annunciator
    const rctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, reducedMotion: 'reduce' });
    const rpage = await rctx.newPage();
    watch(rpage, 'reduced-motion');
    await rpage.goto(`${base}/index.html?replay=${encodeURIComponent(RECORDING)}&speed=10&autoplay=0`);
    await rpage.waitForFunction(() => window.remsConsole && window.remsConsole.state.replay);
    await playUntil(rpage, () => window.remsConsole.store.tlm?.master === 2, null, 'reduced motion warning');
    const rcls = await rpage.getAttribute('#master', 'class');
    const anim = await rpage.$eval('#master', (e) => getComputedStyle(e).animationName);
    if (!/unack-static/.test(rcls) || anim !== 'none') problems.push(`reduced motion: class "${rcls}", animation "${anim}"`);
    await rctx.close();

    // 7. standalone single file from file:// (ES modules cannot load from file:// in Chromium)
    const sa = path.join(DASH, 'rems_console_standalone.html');
    if (existsSync(sa)) {
      const sctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
      const sp = await sctx.newPage();
      watch(sp, 'standalone');
      await sp.goto(pathToFileURL(sa).href);
      await sp.waitForFunction(() => !!window.remsConsole);
      await sp.setInputFiles('#file-in', path.join(DASH, RECORDING));
      await sp.waitForFunction(() => window.remsConsole.store.tlm !== null, null, { timeout: 10000 });
      console.log('standalone from file:// decodes the recording: ok');
      await sctx.close();
    } else {
      problems.push('rems_console_standalone.html missing');
    }
  } finally {
    await browser.close();
    proc.kill();
  }
  console.log('screenshots:\n  ' + shots.join('\n  '));
  if (problems.length) {
    console.error('PROBLEMS:\n  ' + problems.join('\n  '));
    process.exit(1);
  }
  console.log('no console errors');
}

main().catch((e) => {
  console.error(e);
  if (problems.length) console.error('PROBLEMS:\n  ' + problems.join('\n  '));
  process.exit(1);
});
