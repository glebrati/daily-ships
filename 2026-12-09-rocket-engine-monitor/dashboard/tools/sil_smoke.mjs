// sil_smoke.mjs : end to end check against the software in the loop simulator.
// Starts bridge.py with --sil (rems_sil --realtime --profile faults), opens the
// console in headless Chromium, operates the command panel like an operator
// and checks that every command is answered by an ACK from the simulator:
// PING, GET INFO, GET CONFIG, SET_MODE RECORD and MONITOR, ACK ALARMS, RUN BIT,
// LOG_DUMP of the records written in RECORD mode into a CSV download,
// EXC_ENABLE off and on, SET_LIMITS and SET_CAL (in CAL mode) read back through
// GET_CONFIG, SAVE_CONFIG and LOG_ERASE. That is all twelve ICD host commands.
// Saves screenshots/10_sil_live_commands.png and 11_sil_live_monitor.png.
// Fails on any console error, refused or missing ACK.
//
//   node dashboard/tools/sil_smoke.mjs [--sil firmware/build/rems_sil]
import { createRequire } from 'node:module';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readdirSync, statSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const DASH = fileURLToPath(new URL('..', import.meta.url));
const ROOT = path.resolve(DASH, '..');
const args = process.argv.slice(2);
const i = args.indexOf('--sil');
const SIL = path.resolve(ROOT, i >= 0 ? args[i + 1] : 'firmware/build/rems_sil');
const problems = [];

function startBridge(recDir) {
  return new Promise((resolve, reject) => {
    const p = spawn('python3', [path.join(DASH, 'bridge', 'bridge.py'), '--sil', SIL, '--port', '0', '--recordings', recDir],
      { stdio: ['ignore', 'pipe', 'pipe'] });
    let buf = '';
    p.stdout.on('data', (d) => {
      buf += d.toString();
      const m = buf.match(/http:\/\/([\d.]+):(\d+)\//);
      if (m) resolve({ proc: p, base: `http://${m[1]}:${m[2]}` });
    });
    p.stderr.on('data', () => {}); // simulator log
    p.on('exit', (code) => reject(new Error('bridge exited ' + code)));
    setTimeout(() => reject(new Error('bridge did not start')), 10000);
  });
}

async function main() {
  if (!existsSync(SIL)) throw new Error('no simulator at ' + SIL);
  const recDir = mkdtempSync(path.join(tmpdir(), 'rems-sil-'));
  const { proc, base } = await startBridge(recDir);
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2, acceptDownloads: true });
  const page = await ctx.newPage();
  page.on('console', (m) => m.type() === 'error' && problems.push('console error: ' + m.text()));
  page.on('pageerror', (e) => problems.push('page error: ' + e.message));
  try {
    await page.goto(base + '/index.html');
    await page.waitForFunction(() => window.remsConsole?.link.canCommand && window.remsConsole.store.tlm, null, { timeout: 15000 });
    await page.evaluate(() => window.remsConsole.showPage('command'));

    // operate a button (optionally confirm the dialog, typing a word if asked) and wait for
    // the ACK of the command it sent
    const expectOk = async (label, cmd, { confirm = false, typed = null, scope = '#commands' } = {}) => {
      const n0 = await page.evaluate(() => window.remsConsole.link.history.length);
      await page.click(`${scope} button:text-is("${label}")`);
      if (confirm || typed) {
        await page.waitForSelector('#dlg[open]');
        if (typed) await page.fill('#dlg-typed', typed);
        await page.click('#dlg-ok');
      }
      const st = await page.waitForFunction(([n, c]) => {
        const h = window.remsConsole.link.history;
        const e = h.slice(0, h.length - n).reverse().find((x) => x.name === c);
        return e && e.statusName !== 'PENDING' ? e.statusName : false;
      }, [n0, cmd], { timeout: 5000 }).then((x) => x.jsonValue());
      console.log(`${label.padEnd(16)} -> ${cmd} ACK ${st}`);
      if (st !== 'OK') problems.push(`${label}: ACK ${st}`);
    };

    await expectOk('PING', 'PING');
    await expectOk('GET INFO', 'GET_INFO');
    await expectOk('GET CONFIG', 'GET_CONFIG');
    await expectOk('RECORD', 'SET_MODE', { confirm: true });
    await page.waitForFunction(() => window.remsConsole.store.tlm.mode === 3, null, { timeout: 3000 }); // RECORD
    await page.waitForTimeout(3000); // three seconds of 100 Hz records into the NOR log model
    await expectOk('MONITOR', 'SET_MODE', { confirm: true });
    await expectOk('ACK ALARMS', 'ACK_ALARMS');
    await expectOk('RUN BIT', 'RUN_BIT', { confirm: true });

    // LOG_DUMP of the first 200 records into CSV
    await page.waitForFunction(() => (window.remsConsole.store.health?.log_records ?? 0) >= 200, null, { timeout: 5000 });
    await page.fill('#logdump input >> nth=1', '200');
    const dl = page.waitForEvent('download', { timeout: 10000 });
    await page.click('#logdump button:text-is("DOWNLOAD CSV")');
    const csvPath = path.join(recDir, 'log.csv');
    await (await dl).saveAs(csvPath);
    const rows = readFileSync(csvPath, 'utf8').trimEnd().split('\r\n');
    console.log(`LOG_DUMP     -> ${rows.length - 1} records in CSV, header ${rows[0].split(',').length} columns`);
    if (rows.length !== 201) problems.push(`LOG_DUMP CSV has ${rows.length - 1} records, expected 200`);
    if (rows.slice(1).some((r) => !r.endsWith(',1'))) problems.push('LOG_DUMP CSV has records with a bad CRC');

    // excitation off and on again
    await expectOk('EXCITATION OFF', 'EXC_ENABLE', { confirm: true });
    await page.waitForFunction(() => !((window.remsConsole.store.tlm.valid_mask >> 2) & 1), null, { timeout: 3000 })
      .catch(() => problems.push('P1 still valid with excitation off'));
    await expectOk('EXCITATION ON', 'EXC_ENABLE', { confirm: true });

    // SET_LIMITS on TC1 from the config editor, read back through GET_CONFIG
    await page.evaluate(() => window.remsConsole.showPage('config'));
    await page.click('#config tbody tr:nth-child(1)');
    await page.fill('#ed-ch', '140');
    await expectOk('SEND SET_LIMITS', 'SET_LIMITS', { confirm: true, scope: '#config' });
    await page.waitForFunction(() => window.remsConsole.store.config[0].caution_hi === 140, null, { timeout: 3000 })
      .catch(() => problems.push('TC1 caution high not read back as 140'));
    // SET_CAL is refused outside CAL mode by the console; enter CAL, change the TC1 offset, read back
    await page.evaluate(() => window.remsConsole.showPage('command'));
    await expectOk('CAL', 'SET_MODE', { confirm: true });
    await page.waitForFunction(() => window.remsConsole.store.tlm.mode === 4, null, { timeout: 3000 });
    await page.evaluate(() => window.remsConsole.showPage('config'));
    await page.click('#config tbody tr:nth-child(1)');
    await page.fill('#ed-offset', '0.5');
    await expectOk('SEND SET_CAL', 'SET_CAL', { confirm: true, scope: '#config' });
    await page.waitForFunction(() => window.remsConsole.store.config[0].offset === 0.5, null, { timeout: 3000 })
      .catch(() => problems.push('TC1 offset not read back as 0.5'));
    await page.fill('#ed-offset', '0');
    await expectOk('SEND SET_CAL', 'SET_CAL', { confirm: true, scope: '#config' });
    await expectOk('SAVE CONFIG', 'SAVE_CONFIG', { confirm: true, scope: '#config' });
    await page.evaluate(() => window.remsConsole.showPage('command'));
    await expectOk('MONITOR', 'SET_MODE', { confirm: true });

    // erase the flash log (typed confirmation), then the record count drops to zero
    await expectOk('ERASE LOG', 'LOG_ERASE', { typed: 'ERASE' });
    await page.waitForFunction(() => window.remsConsole.store.health?.log_records === 0, null, { timeout: 4000 })
      .catch(() => problems.push('log not empty after LOG_ERASE'));

    await page.evaluate(() => document.getElementById('toasts')?.replaceChildren());
    await page.screenshot({ path: path.join(DASH, 'screenshots', '10_sil_live_commands.png') });
    await page.evaluate(() => window.remsConsole.showPage('monitor'));
    await page.waitForTimeout(600);
    await page.screenshot({ path: path.join(DASH, 'screenshots', '11_sil_live_monitor.png') });

    const s = await page.evaluate(() => {
      const { link, store } = window.remsConsole;
      return { frames: link.deframer.stats.frames, errors: link.deframer.errors, seqLost: store.seqLost, cmds: link.history.length };
    });
    console.log('live link:', JSON.stringify(s));
    if (s.errors) problems.push(`${s.errors} decoder errors on the live SIL link`);
  } finally {
    await browser.close();
    proc.kill();
    await new Promise((r) => proc.once('exit', r));
  }
  const recs = readdirSync(recDir).filter((f) => f.endsWith('.rems'));
  const size = recs.reduce((n, f) => n + statSync(path.join(recDir, f)).size, 0);
  console.log(`bridge recording: ${recs.length} file, ${size} bytes`);
  if (!recs.length || !size) problems.push('bridge wrote no recording');
  rmSync(recDir, { recursive: true, force: true });
  if (problems.length) {
    console.error('PROBLEMS:\n  ' + problems.join('\n  '));
    process.exit(1);
  }
  console.log('SIL end to end: ok');
}

main().catch((e) => {
  console.error(e);
  if (problems.length) console.error('PROBLEMS:\n  ' + problems.join('\n  '));
  process.exit(1);
});
