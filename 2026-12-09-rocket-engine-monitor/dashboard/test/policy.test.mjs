// Project rules that can be checked mechanically: the single file build is
// in sync, nothing is loaded from the network, the prose style holds, the
// command surface is exactly the ICD host commands, and no control of the
// test article exists anywhere in the console.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import * as icd from '../js/icd.js';

const DASH = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = (rel) => readFileSync(path.join(DASH, rel), 'utf8');

function textFiles(dir = DASH, out = []) {
  for (const name of readdirSync(dir)) {
    if (name === '__pycache__' || name === 'node_modules' || name.startsWith('.')) continue;
    const p = path.join(dir, name);
    if (statSync(p).isDirectory()) textFiles(p, out);
    else if (/\.(js|mjs|html|css|py|md|json)$/.test(name)) out.push(p);
  }
  return out;
}

// built from code points so this file passes its own scans
const LONG_DASH = new RegExp('[' + String.fromCharCode(0x2013, 0x2014) + ']');
const VENDOR = new RegExp('\\b(' + ['cl' + 'aude', 'chat' + 'gpt', 'gp' + 't-?\\d\\w*', 'open' + 'ai', 'anth' + 'ropic', 'gem' + 'ini', 'lla' + 'ma', 'co' + 'pilot', 'mis' + 'tral'].join('|') + ')\\b', 'i');

const WEB = ['index.html', 'css/console.css', ...readdirSync(path.join(DASH, 'js')).map((f) => 'js/' + f), 'rems_console_standalone.html'];

test('rems_console_standalone.html is regenerated from the current sources', () => {
  const r = spawnSync('python3', [path.join(DASH, 'tools', 'make_standalone.py'), '--check'], { encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr || r.stdout);
});

test('zero cloud dependency: no remote URL, import or font in anything the browser loads', () => {
  for (const f of WEB) {
    const s = read(f);
    assert.doesNotMatch(s, /\bhttps?:\/\//i, `${f} references a remote URL`);
    assert.doesNotMatch(s, /@import|@font-face/i, `${f} imports CSS or fonts`);
    for (const m of s.matchAll(/url\(\s*['"]?([^'")]+)/g)) assert.ok(m[1].startsWith('data:'), `${f}: url(${m[1]})`);
    for (const m of s.matchAll(/\b(?:src|href)="([^"]+)"/g)) {
      assert.ok(!/^\w+:\/\//.test(m[1]) && !m[1].startsWith('//'), `${f}: ${m[0]}`);
    }
  }
});

test('prose style: no em dash or en dash in any dashboard file', () => {
  for (const f of textFiles()) {
    const s = readFileSync(f, 'utf8');
    const i = s.search(LONG_DASH);
    assert.equal(i, -1, `${path.relative(DASH, f)} has a long dash near: ${s.slice(Math.max(0, i - 30), i + 30)}`);
  }
});

test('prose style: no spaced hyphen used as punctuation in README and page text', () => {
  const readme = read('README.md');
  readme.split('\n').forEach((line, n) => assert.doesNotMatch(line, /\S - /, `README.md:${n + 1}: ${line}`));
  const html = read('index.html').replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, '');
  const text = html.replace(/<[^>]+>/g, '\n');
  assert.doesNotMatch(text, /\S - /);
  for (const m of html.matchAll(/\b(?:title|placeholder|aria-label)="([^"]*)"/g)) assert.doesNotMatch(m[1], /\S - /);
});

test('README states that no hardware exists yet', () => {
  const s = read('README.md');
  assert.match(s, /no hardware exists yet/i);
  assert.match(s, /simulat/i);
});

test('command surface is exactly the twelve ICD host commands', () => {
  assert.deepEqual(Object.keys(icd.CMD), ['PING', 'GET_INFO', 'SET_MODE', 'ACK_ALARMS', 'SET_LIMITS', 'SET_CAL', 'GET_CONFIG',
    'LOG_DUMP', 'LOG_ERASE', 'EXC_ENABLE', 'RUN_BIT', 'SAVE_CONFIG']);
  for (let id = 0; id < 256; id++) {
    if (Object.values(icd.CMD).includes(id)) continue;
    assert.throws(() => icd.encodeCommand(id, {}), undefined, `command 0x${id.toString(16)} must not encode`);
  }
  // the host can only request the three operator modes
  for (const m of [icd.MODE.BOOT, icd.MODE.BIT, icd.MODE.SAFE, 7]) assert.throws(() => icd.encodeCommand(icd.CMD.SET_MODE, { mode: m }));
});

test('monitoring only: no control of ignition, valves, propellant or pressurisation', () => {
  const forbidden = /\b(ignit\w*|igniter|valves?|propellants?|pressuri[sz]\w*|arm(ed|ing)?|fire|firing|launch|abort|purge|vent(ing)?|solenoid|countdown)\b/i;
  // every static control in the page
  const html = read('index.html');
  for (const m of html.matchAll(/<(button|label|option|input)\b[^>]*>([\s\S]*?)<\/\1>|<(button|input)\b[^>]*>/g)) {
    assert.doesNotMatch(m[0].replace(/<[^>]+>/g, ' ') + ' ' + (m[0].match(/title="([^"]*)"/)?.[1] ?? ''), forbidden, m[0]);
  }
  // every button label built in JS: h('button...', {...}, 'LABEL')
  for (const f of readdirSync(path.join(DASH, 'js'))) {
    const s = read('js/' + f);
    for (const m of s.matchAll(/h\('button[^']*'[^\n]*?'([^']+)'\)/g)) assert.doesNotMatch(m[1], forbidden, `${f}: ${m[0]}`);
    for (const m of s.matchAll(/(?:confirm|title):\s*'([^']+)'/g)) assert.doesNotMatch(m[1], forbidden, `${f}: ${m[0]}`);
  }
  // the only place these words may appear is the scope statement saying they do not exist
  const ctl = read('js/control.js');
  assert.match(ctl, /It has no ignition, valve, propellant or pressurisation controls/);
});

test('no AI model or vendor names in the package', () => {
  for (const f of textFiles()) {
    const m = readFileSync(f, 'utf8').match(VENDOR);
    assert.equal(m, null, `${path.relative(DASH, f)} mentions ${m?.[0]}`);
  }
});
