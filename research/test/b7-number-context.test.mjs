import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { decide } from '../tools/b7-lookup-guard.mjs';
import { decideContext, processTrace, runCli } from '../tools/b7-number-context.mjs';

const SITE = 'BIRCH';
const QUESTION = `How many units are listed for ${SITE}?`;

// The number box ends at x=240 and is 20 high, so the last eligible x is 400.
const word = (text, x, y = 100, width = 30, height = 20) => ({ text, box: [x, y, width, height] });
const label = word(SITE, 100, 100, 80);
const number = word('123', 200, 100, 40);
const input = (...extra) => ({ question: QUESTION, firstKind: 'crop', words: [label, number, ...extra] });
const run = (...extra) => decideContext(input(...extra));
const expected = (action, reason, windowTokens) => ({ action, reason, windowTokens });

test('fixture is a unique pair under #182', () => {
  const legacy = decide(input());
  assert.equal(legacy.reason, 'unique_pair');
  assert.equal(legacy.pairCount, 1);
});

test('same-line identifier cue requests fallback', () => {
  assert.deepEqual(run(word('(purchase', 250), word('ref.)', 290)),
    expected('fallback', 'reference_cue', ['purchase', 'ref']));
});

test('every identifier marker is recognized', () => {
  for (const marker of ['id', 'ref', 'no', 'number', 'code', 'reference', 'identifier']) {
    assert.equal(run(word(marker, 250)).reason, 'reference_cue', marker);
  }
});

test('a unit cue strictly before the identifier keeps', () => {
  for (const unit of ['unit', 'units', 'pcs', 'pieces']) {
    assert.deepEqual(run(word(unit, 250), word('(order', 290), word('ID)', 330)),
      expected('keep', 'unit_before_reference', [unit, 'order', 'id']));
  }
  assert.equal(run(word('ref', 250), word('units', 290)).reason, 'reference_cue');
});

test('unknown aliases, partial words and non-ASCII look-alikes do not match', () => {
  for (const text of ['waybill', 'docket', 'slip', 'ticket', 'refs', 'ids', 'n0', '1d', 'order-id', 'ｒｅｆ', 'réf']) {
    assert.equal(run(word(text, 250)).reason, 'no_reference_cue', text);
  }
});

test('normalization trims, strips edge ASCII punctuation and lowercases ASCII only', () => {
  assert.deepEqual(run(word('  [REF.]: ', 250)).windowTokens, ['ref']);
  assert.deepEqual(run(word('\u00c9', 250)).windowTokens, ['\u00c9']);
  assert.deepEqual(run(word('\u201cref\u201d', 250)).windowTokens, ['\u201cref\u201d']);
});

test('punctuation-only words do not use window slots and the window holds three', () => {
  assert.deepEqual(run(word('(', 245), word('--', 260), word('a', 280), word('b', 300), word('c', 320), word('ref', 340)),
    expected('keep', 'no_reference_cue', ['a', 'b', 'c']));
});

test('horizontal boundaries are inclusive and measured from the number', () => {
  assert.deepEqual(run(word('ref', 240)).windowTokens, ['ref']);
  assert.deepEqual(run(word('ref', 400)).windowTokens, ['ref']);
  assert.deepEqual(run(word('ref', 401)), expected('keep', 'no_reference_cue', []));
  assert.deepEqual(run(word('ref', 239)).windowTokens, []);
  assert.deepEqual(run(word('purchase', 300), word('ref', 401)).windowTokens, ['purchase']);
});

test('vertical overlap of half the shorter height is inclusive', () => {
  assert.deepEqual(run(word('ref', 250, 110)).windowTokens, ['ref']);
  assert.deepEqual(run(word('ref', 250, 111)).windowTokens, []);
  assert.deepEqual(run(word('ref', 250, 115, 30, 10)).windowTokens, ['ref']);
  assert.deepEqual(run(word('ref', 250, 116, 30, 10)).windowTokens, []);
});

test('words without positive area are ignored', () => {
  assert.deepEqual(run(word('ref', 250, 100, 0), word('code', 260, 100, 30, 0)).windowTokens, []);
});

test('order is left x then original index, without mutating the input', () => {
  const value = input(word('later', 300), word('first', 250), word('second', 250));
  const before = structuredClone(value);
  assert.deepEqual(decideContext(value).windowTokens, ['first', 'second', 'later']);
  assert.deepEqual(value, before);
});

test('already gated, ambiguous and original-first decisions propagate', () => {
  const cases = [
    { question: QUESTION, firstKind: 'original', words: [] },
    { question: QUESTION, firstKind: 'crop', words: [] },
    input(word('456', 260, 100, 40), word('ref', 310)),
    { question: QUESTION, firstKind: 'crop', words: [label, number, word(SITE, 100, 200, 80), word('456', 200, 200, 40)] },
  ];
  for (const value of cases) {
    const legacy = decide(value);
    assert.notEqual(legacy.reason, 'unique_pair');
    assert.deepEqual(decideContext(value), expected(legacy.action, legacy.reason, []));
  }
});

test('private or extra inputs are rejected', () => {
  for (const key of ['layout', 'pageClass', 'phrase', 'source']) {
    assert.throws(() => decideContext({ ...input(), [key]: 'private' }));
  }
});

const hash = (value) => value.toString(16).padStart(64, '0');

function traceRow(index, value = input(word('ref', 250))) {
  const legacy = decide(value);
  return {
    id: `q${String(index + 1).padStart(3, '0')}`,
    pageId: `p${String(index + 1).padStart(2, '0')}`,
    sourceSha256: hash(index + 1),
    firstSha256: hash(index + 101),
    ...value,
    action: legacy.action,
    reason: legacy.reason,
    pairCount: legacy.pairCount,
  };
}

const roster = () => Array.from({ length: 24 }, (_, index) => traceRow(index));
const jsonl = (rows) => rows.map((row) => `${JSON.stringify(row)}\n`).join('');
const changed = (changes) => {
  const rows = roster();
  rows[1] = { ...rows[1], ...changes };
  return jsonl(rows);
};

test('trace output preserves order and identity with exact keys', () => {
  const rows = roster();
  const output = processTrace(jsonl(rows));
  assert.equal(output.length, 24);
  output.forEach((record, index) => {
    assert.deepEqual(Object.keys(record),
      ['id', 'pageId', 'sourceSha256', 'firstSha256', 'action', 'reason', 'windowTokens']);
    for (const key of ['id', 'pageId', 'sourceSha256', 'firstSha256']) assert.equal(record[key], rows[index][key]);
    assert.equal(record.reason, 'reference_cue');
  });
});

test('ocr_error propagates only in its exact shape', () => {
  const error = { words: [], action: 'fallback', reason: 'ocr_error', pairCount: null };
  const record = processTrace(changed(error))[1];
  assert.equal(record.action, 'fallback');
  assert.equal(record.reason, 'ocr_error');
  assert.deepEqual(record.windowTokens, []);
  for (const bad of [{ firstKind: 'original' }, { words: [label] }, { action: 'keep' }, { pairCount: 0 }]) {
    assert.throws(() => processTrace(changed({ ...error, ...bad })), /trace_(ocr_error_invalid|original_has_words)/);
  }
});

test('baseline claims, identities, hashes and roster are verified', () => {
  for (const bad of [{ action: 'other' }, { reason: 'other' }, { pairCount: 7 }]) {
    assert.throws(() => processTrace(changed(bad)), /trace_legacy_mismatch/);
  }
  assert.throws(() => processTrace(changed({ id: 'q049' })), /trace_id_invalid/);
  assert.throws(() => processTrace(changed({ pageId: 'p25' })), /trace_page_invalid/);
  assert.throws(() => processTrace(changed({ sourceSha256: 'x' })), /trace_hash_invalid/);
  assert.throws(() => processTrace(changed({ firstSha256: 'x' })), /trace_hash_invalid/);
  for (const duplicate of [{ id: 'q001' }, { pageId: 'p01' }, { sourceSha256: hash(1) }]) {
    assert.throws(() => processTrace(changed(duplicate)), /trace_identity_duplicate/);
  }
  assert.throws(() => processTrace(jsonl(roster().slice(1))), /trace_row_count_invalid/);
});

test('CLI publishes once, never overwrites and leaves no temporary file', async (t) => {
  const directory = await mkdtemp(join(tmpdir(), 'b7-context-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const trace = join(directory, 'trace.jsonl');
  const out = join(directory, 'out.jsonl');
  await writeFile(trace, jsonl(roster()));
  const argv = ['--trace', trace, '--out', out];
  await runCli(argv);
  const first = await readFile(out, 'utf8');
  assert.equal(first, jsonl(processTrace(jsonl(roster()))));
  await assert.rejects(runCli(argv), /output_exists/);
  assert.equal(await readFile(out, 'utf8'), first);
  assert.deepEqual((await readdir(directory)).sort(), ['out.jsonl', 'trace.jsonl']);
  await assert.rejects(runCli(['--trace', trace]), /arguments_invalid/);
});

test('CLI errors do not quote trace data', async (t) => {
  const directory = await mkdtemp(join(tmpdir(), 'b7-context-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const trace = join(directory, 'trace.jsonl');
  await writeFile(trace, 'PRIVATE-VALUE\n'.repeat(24));
  const script = fileURLToPath(new URL('../tools/b7-number-context.mjs', import.meta.url));
  const result = spawnSync(process.execPath, [script, '--trace', trace, '--out', join(directory, 'out.jsonl')],
    { encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.equal(result.stderr.trim(), 'trace_json_invalid');
  assert.deepEqual(await readdir(directory), ['trace.jsonl']);
});
