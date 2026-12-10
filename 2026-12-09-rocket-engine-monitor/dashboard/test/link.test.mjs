// Link behaviour against a scripted device (ICD section 2 host rules):
// rejecting ACKs are reported as rejected commands with their name, not as
// timeouts; intact device messages with a wrong payload length are dropped
// and counted, never thrown at the UI; unmatched ACKs are reported.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as icd from '../js/icd.js';
import { TelemetryStore } from '../js/store.js';
import { Link, ACK_REASON } from '../js/link.js';

/** Fake live transport: answers each host command with the ACK status chosen by `answer`. */
function fakeDevice(answer) {
  let seq = 100;
  const dev = {
    kind: 'bridge', label: 'fake device', readOnly: false, sent: [],
    async connect(onBytes, onStatus) {
      dev.onBytes = onBytes;
      onStatus({ state: 'connected', detail: 'test' });
    },
    async write(wire) {
      const pkt = icd.unframe(wire.subarray(0, wire.length - 1));
      dev.sent.push(pkt);
      const status = answer(pkt);
      if (status === null) return; // silent device
      const ack = icd.frame(icd.MSG.ACK, seq++, 1234, icd.encodeAck({ cmd_id: pkt.msgId, status, cmd_seq: pkt.seq }));
      setTimeout(() => dev.onBytes(ack), 5);
    },
    async disconnect() {},
  };
  return dev;
}

async function connected(answer) {
  const store = new TelemetryStore();
  const link = new Link(store);
  const dev = fakeDevice(answer);
  await link.connect(dev);
  return { store, link, dev };
}

test('ACK OK resolves the command with its round trip', async () => {
  const { link, store } = await connected(() => icd.ACK_STATUS.OK);
  const e = await link.send(icd.CMD.PING);
  assert.equal(e.statusName, 'OK');
  assert.equal(e.status, 0);
  assert.ok(e.rttMs >= 0 && e.rttMs < 1000);
  assert.ok(store.events.some((x) => x.name === 'ACK' && /^PING seq 0: OK/.test(x.text)));
  await link.disconnect();
});

for (const [statusName, status] of [['BAD_LEN', icd.ACK_STATUS.BAD_LEN], ['UNKNOWN', icd.ACK_STATUS.UNKNOWN],
  ['BAD_ARG', icd.ACK_STATUS.BAD_ARG], ['BAD_STATE', icd.ACK_STATUS.BAD_STATE], ['BUSY', icd.ACK_STATUS.BUSY]]) {
  test(`ACK ${statusName} is shown as a rejected command with its name, not a timeout`, async () => {
    const { link, store } = await connected(() => status);
    const t0 = Date.now();
    const e = await link.send(icd.CMD.GET_CONFIG);
    assert.ok(Date.now() - t0 < 1000, 'resolved by the ACK, well before the timeout');
    assert.equal(e.status, status);
    assert.equal(e.statusName, statusName);
    assert.notEqual(e.statusName, 'TIMEOUT');
    assert.equal(link.history[0], e);
    const ev = store.events.find((x) => x.name === 'ACK');
    assert.equal(ev.sev, 1);
    assert.equal(ev.text.startsWith(`GET_CONFIG seq 0 rejected by the device: ${statusName}, ${ACK_REASON[status]}`), true, ev.text);
    assert.ok(!store.events.some((x) => /no ACK/.test(x.text)));
    await link.disconnect();
  });
}

test('no ACK at all ends as TIMEOUT', async () => {
  const { link } = await connected(() => null);
  const e = await link.send(icd.CMD.PING);
  assert.equal(e.statusName, 'TIMEOUT');
  assert.equal(e.status, null);
  await link.disconnect();
});

test('an ACK that answers nothing pending is reported, not matched', async () => {
  const { link, store } = await connected(() => null);
  link.ingest(icd.frame(icd.MSG.ACK, 7, 0, icd.encodeAck({ cmd_id: icd.CMD.SET_CAL, status: icd.ACK_STATUS.UNKNOWN, cmd_seq: 999 })));
  const ev = store.events.find((x) => x.name === 'ACK');
  assert.match(ev.text, /^Unmatched ACK for SET_CAL seq 999: UNKNOWN/);
  await link.disconnect();
});

test('in a replay, ACKs belong to the recorded session and are logged as info, not as a caution', async () => {
  const store = new TelemetryStore();
  const link = new Link(store);
  const rec = { kind: 'replay', label: 'rec', readOnly: true, async connect(onBytes, onStatus) { rec.onBytes = onBytes; onStatus({ state: 'connected', detail: 'test' }); }, async write() {}, async disconnect() {} };
  await link.connect(rec);
  link.ingest(icd.frame(icd.MSG.ACK, 7, 0, icd.encodeAck({ cmd_id: icd.CMD.PING, status: icd.ACK_STATUS.OK, cmd_seq: 12 })));
  const ev = store.events.find((x) => x.name === 'ACK');
  assert.match(ev.text, /^Recorded ACK for PING seq 12: OK/);
  assert.equal(ev.sev, 0);
  await link.disconnect();
});

test('intact device message with the wrong payload length is dropped and counted, the link keeps going', async () => {
  const { link, store } = await connected(() => icd.ACK_STATUS.OK);
  const good = icd.frame(icd.MSG.HEALTH, 1, 1000, new Uint8Array(icd.PAYLOAD_LEN.HEALTH));
  const shortTlm = icd.frame(icd.MSG.TLM, 2, 1010, new Uint8Array(icd.PAYLOAD_LEN.TLM - 4));
  const longEvent = icd.frame(icd.MSG.EVENT, 3, 1020, new Uint8Array(icd.PAYLOAD_LEN.EVENT + 1));
  const emptyInfo = icd.frame(icd.MSG.INFO, 4, 1030);
  assert.doesNotThrow(() => link.ingest(new Uint8Array([...good, ...shortTlm, ...longEvent, ...emptyInfo, ...good])));
  assert.equal(link.deframer.stats.length, 3);
  assert.equal(link.deframer.stats.crc + link.deframer.stats.cobs, 0);
  assert.equal(link.deframer.errors, 3, 'length errors are part of the link error count shown in the console');
  assert.equal(store.counts.HEALTH, 2);
  assert.equal(store.tlm, null);
  assert.equal(store.info, null);
  assert.ok(store.events.some((x) => x.name === 'RX ERROR' && /length 3/.test(x.text)));
  // commands still work afterwards
  assert.equal((await link.send(icd.CMD.PING)).statusName, 'OK');
  await link.disconnect();
});

test('commands go out as valid ICD frames with increasing sequence numbers', async () => {
  const { link, dev } = await connected(() => icd.ACK_STATUS.OK);
  await link.send(icd.CMD.SET_MODE, { mode: icd.MODE.RECORD });
  await link.send(icd.CMD.LOG_ERASE, { magic: icd.ERASE_MAGIC });
  assert.deepEqual(dev.sent.map((p) => [p.msgId, p.seq, p.tMs, p.payload.length]),
    [[icd.CMD.SET_MODE, 0, 0, 1], [icd.CMD.LOG_ERASE, 1, 0, 4]]);
  await link.disconnect();
});
