import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { decide } from '../tools/b7-lookup-guard.mjs';
import { decideColumn, processTrace, runCli } from '../tools/b7-table-column.mjs';

const question = 'How many units are listed for CEDAR?';
const word = (text, x, y, w, h = 10) => ({ text, box: [x, y, w, h] });
const site = (x = 10, y = 10, w = 40, h = 10) => word('SITE', x, y, w, h);
const units = (x = 100, y = 10, w = 50, h = 10) => word('UNITS', x, y, w, h);
const target = (x = 10, y = 40) => word('CEDAR', x, y, 50);
const number = (x = 100, y = 40, text = '12') => word(text, x, y, 20);
const table = () => [site(), units(), target(), number()];
const run = (words, firstKind = 'crop') => decideColumn({ question, firstKind, words });
const kept = { action: 'keep', reason: 'table_column_match', headerPairCount: 1 };
const noHeader = { action: 'fallback', reason: 'no_table_header', headerPairCount: 0 };

test('keeps a unique pair under one aligned header, ignoring token whitespace', () => {
  assert.deepEqual(run(table()), kept);
  assert.deepEqual(run([word(' SITE ', 10, 10, 40), units(), target(), number()]), kept);
});

test('missing, punctuated, differently cased or code headings do not qualify', () => {
  assert.deepEqual(run([target(), number()]), noHeader);
  assert.deepEqual(run([units(), target(), number()]), noHeader);
  assert.deepEqual(run([site(), target(), number()]), noHeader);
  for (const text of ['SITE:', 'Site', 'AB-12']) {
    assert.deepEqual(run([word(text, 10, 10, 40), units(), target(), number()]), noHeader);
  }
});

test('counts every index-distinct qualifying header pair', () => {
  const ambiguous = (headerPairCount) => ({ action: 'fallback', reason: 'ambiguous_table_header', headerPairCount });
  assert.deepEqual(run([...table(), site(10, 22), units(100, 22)]), ambiguous(2));
  assert.deepEqual(run([...table(), site()]), ambiguous(2));
  assert.deepEqual(run([...table(), site(), units()]), ambiguous(4));
});

test('current rule keeps a misaligned quantity that the proposed rule rejects', () => {
  const words = [site(), units(), target(), number(200)];
  assert.equal(decide({ question, firstKind: 'crop', words }).reason, 'unique_pair');
  assert.deepEqual(run(words), noHeader);
});

test('left-edge alignment bounds are inclusive on both columns', () => {
  assert.deepEqual(run([site(), units(), target(30), number()]), kept);
  assert.deepEqual(run([site(), units(), target(30.5), number()]), noHeader);
  assert.deepEqual(run([site(), units(), target(), number(125)]), kept);
  assert.deepEqual(run([site(), units(), target(), number(125.5)]), noHeader);
  assert.deepEqual(run([site(), units(), target(), number(75)]), kept);
  assert.deepEqual(run([site(), units(), target(), number(74.5)]), noHeader);
});

test('header order and vertical overlap bounds are inclusive', () => {
  assert.deepEqual(run([site(), units(50), target(), number(60)]), kept);
  assert.deepEqual(run([site(), units(49), target(), number(60)]), noHeader);
  assert.deepEqual(run([site(), units(100, 15), target(), number()]), kept);
  assert.deepEqual(run([site(), units(100, 15.5), target(), number()]), noHeader);
});

test('both header bottoms must not pass the top of the paired row', () => {
  assert.deepEqual(run([site(10, 30), units(100, 30), target(), number()]), kept);
  assert.deepEqual(run([site(10, 31), units(100, 31), target(), number()]), noHeader);
  assert.deepEqual(run([site(10, 60), units(100, 60), target(), number()]), noHeader);
  assert.deepEqual(run([site(10, 29), units(100, 29), target(), number(100, 38)]), noHeader);
});

test('zero-area words never form a header or a pair', () => {
  assert.deepEqual(run([site(10, 10, 0), units(), target(), number()]), noHeader);
  assert.deepEqual(run([site(), units(100, 10, 50, 0), target(), number()]), noHeader);
  assert.deepEqual(run([...table(), word('SITE', 10, 10, 0)]), kept);
  assert.deepEqual(run([...table(), word('CEDAR', 10, 40, 0)]), kept);
});

test('uses the paired label, not another occurrence of the site name', () => {
  assert.deepEqual(run([word('CEDAR', 300, 70, 50), ...table()]), kept);
});

test('propagates legacy outcomes with a null header count', () => {
  const fallback = (reason) => ({ action: 'fallback', reason, headerPairCount: null });
  assert.deepEqual(run([site(), units(), target(), number(100, 40, '12.')]), fallback('no_pair'));
  assert.deepEqual(run([]), fallback('no_pair'));
  assert.deepEqual(run([...table(), number(130)]), fallback('multiple_pairs'));
  assert.deepEqual(run([], 'original'), { action: 'keep', reason: 'original', headerPairCount: null });
});

test('pure rule rejects metadata and structurally invalid words', () => {
  assert.throws(() => decideColumn({ question, firstKind: 'crop', words: [], id: 'q001' }), /decision_input_invalid/);
  assert.throws(() => run([{ ...target(), confidence: 1 }]), /words_invalid/);
  assert.throws(() => run([{ text: 'CEDAR', box: [0, 0, -1, 1] }]), /words_invalid/);
});

const hash = (value) => createHash('sha256').update(value).digest('hex');

function traceRow(index, words = table(), firstKind = 'crop') {
  const n = String(index + 1).padStart(2, '0');
  return {
    id: `q0${n}`,
    pageId: `p${n}`,
    sourceSha256: hash(`source-${n}`),
    firstSha256: hash('shared-first-view'),
    question,
    firstKind,
    words,
    ...decide({ question, firstKind, words }),
  };
}

function traceRows() {
  const rows = Array.from({ length: 24 }, (_, index) => traceRow(index));
  rows[0] = traceRow(0, [], 'original');
  rows[1] = { ...traceRow(1, []), reason: 'ocr_error', pairCount: null };
  rows[2] = traceRow(2, []);
  rows[3].privateNote = 'DO-NOT-COPY';
  return rows.reverse();
}

const jsonl = (rows) => rows.map((row) => `${JSON.stringify(row)}\n`).join('');

async function workspace(t, content) {
  const directory = await mkdtemp(join(tmpdir(), 'b7-column-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const trace = join(directory, 'trace.jsonl');
  await writeFile(trace, content);
  return { directory, trace, out: join(directory, 'column.jsonl') };
}

test('publishes only whitelisted fields in the input order', async (t) => {
  const rows = traceRows();
  const { directory, trace, out } = await workspace(t, jsonl(rows));
  await runCli(['--trace', trace, '--out', out]);
  const text = await readFile(out, 'utf8');
  const decisions = text.trimEnd().split('\n').map((line) => JSON.parse(line));
  assert.deepEqual(decisions.map(({ id }) => id), rows.map(({ id }) => id));
  for (const decision of decisions) {
    assert.deepEqual(Object.keys(decision),
      ['id', 'pageId', 'sourceSha256', 'firstSha256', 'action', 'reason', 'headerPairCount']);
  }
  const byId = new Map(decisions.map((decision) => [decision.id, decision]));
  assert.equal(byId.get('q001').reason, 'original');
  assert.equal(byId.get('q002').reason, 'ocr_error');
  assert.equal(byId.get('q002').headerPairCount, null);
  assert.equal(byId.get('q003').reason, 'no_pair');
  assert.equal(byId.get('q004').reason, 'table_column_match');
  assert.doesNotMatch(text, /CEDAR|DO-NOT-COPY|question|words/);
  assert.deepEqual((await readdir(directory)).sort(), ['column.jsonl', 'trace.jsonl']);
});

test('rejects corrupt identities and legacy evidence', () => {
  const corruptions = [
    (rows) => rows.pop(),
    (rows) => { rows[1].id = rows[0].id; },
    (rows) => { rows[1].pageId = rows[0].pageId; },
    (rows) => { rows[1].sourceSha256 = rows[0].sourceSha256; },
    (rows) => { rows[0].id = 'q049'; },
    (rows) => { rows[0].pageId = 'p25'; },
    (rows) => { rows[0].firstSha256 = 'bad'; },
    (rows) => { rows[0].action = 'fallback'; },
    (rows) => { rows[0].reason = 'no_pair'; },
    (rows) => { rows[0].pairCount = 2; },
    (rows) => { rows[0].words = [{ text: 'CEDAR' }]; },
    (rows) => { rows.find(({ reason }) => reason === 'ocr_error').words = table(); },
    (rows) => { rows.find(({ reason }) => reason === 'ocr_error').pairCount = 0; },
    (rows) => { rows.find(({ reason }) => reason === 'original').words = table(); },
  ];
  assert.equal(processTrace(jsonl(traceRows())).length, 24);
  for (const corrupt of corruptions) {
    const rows = traceRows();
    corrupt(rows);
    assert.throws(() => processTrace(jsonl(rows)));
  }
});

test('a failed run publishes nothing', async (t) => {
  const rows = traceRows();
  rows[23].pairCount = 7;
  const { directory, trace, out } = await workspace(t, jsonl(rows));
  await assert.rejects(runCli(['--trace', trace, '--out', out]));
  assert.deepEqual(await readdir(directory), ['trace.jsonl']);
});

test('never replaces an existing output or the input trace', async (t) => {
  const content = jsonl(traceRows());
  const { directory, trace, out } = await workspace(t, content);
  await writeFile(out, 'existing');
  await assert.rejects(runCli(['--trace', trace, '--out', out]), /output_exists/);
  await assert.rejects(runCli(['--trace', trace, '--out', trace]), /output_exists/);
  assert.equal(await readFile(out, 'utf8'), 'existing');
  assert.equal(await readFile(trace, 'utf8'), content);
  assert.deepEqual((await readdir(directory)).sort(), ['column.jsonl', 'trace.jsonl']);
});

test('rejects repeated, unknown and extra arguments', async () => {
  for (const argv of [[], ['--trace', 'a', '--trace', 'b'], ['--trace', 'a', '--other', 'b'],
    ['--trace', 'a', '--out', 'b', '--force']]) {
    await assert.rejects(runCli(argv), /arguments_invalid/);
  }
});

test('command line failures report a code without trace data', async (t) => {
  const { trace, out } = await workspace(t, 'SECRET-DATA\n'.repeat(24));
  const tool = fileURLToPath(new URL('../tools/b7-table-column.mjs', import.meta.url));
  const result = spawnSync(process.execPath, [tool, '--trace', trace, '--out', out], { encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.equal(result.stdout, '');
  assert.equal(result.stderr.trim(), 'trace_json_invalid');
});
