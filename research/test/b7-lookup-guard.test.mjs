import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';
import { decide, NETWORK_GUARD, processViews } from '../tools/b7-lookup-guard.mjs';

const QUESTION = 'How many units are listed for CEDAR?';
const sha = (value) => createHash('sha256').update(value).digest('hex');
const word = (text, x, y = 0, w = 50, h = 20) => ({ text, box: [x, y, w, h] });
const run = (words, firstKind = 'crop') => decide({ question: QUESTION, firstKind, words });
const ocrWord = (text, x0, y0, x1, y1) => ({ text, bbox: { x0, y0, x1, y1 } });
const ocrData = (words) => ({ blocks: [{ paragraphs: [{ lines: [{ words }] }] }] });
const goodData = () => ocrData([ocrWord('CEDAR', 0, 0, 50, 20), ocrWord('42', 60, 0, 80, 20)]);

test('exactly one label-number pair keeps the crop', () => {
  assert.deepEqual(run([word('CEDAR', 0), word('42', 60)]), { pairCount: 1, action: 'keep', reason: 'unique_pair' });
});

test('repeated numbers or targets are counted without deduplication', () => {
  const numbers = run([word('CEDAR', 0), word('42', 60), word('42', 120)]);
  assert.deepEqual(numbers, { pairCount: 2, action: 'fallback', reason: 'multiple_pairs' });
  assert.equal(run([word('CEDAR', 0), word('CEDAR', 0), word('42', 60)]).pairCount, 2);
});

test('a routing-code lookalike is a known false keep', () => {
  assert.equal(run([word('CEDAR', 0), word('4567', 60)]).action, 'keep');
});

test('vertical overlap includes the exact half boundary', () => {
  assert.equal(run([word('CEDAR', 0), word('42', 60, 10)]).pairCount, 1);
  assert.equal(run([word('CEDAR', 0), word('42', 60, 11)]).pairCount, 0);
  assert.equal(run([word('CEDAR', 0), word('42', 60, 15, 20, 10)]).pairCount, 1);
});

test('the number must start at or after the label right edge', () => {
  assert.equal(run([word('CEDAR', 0), word('42', 50)]).pairCount, 1);
  assert.equal(run([word('CEDAR', 0), word('42', 49)]).reason, 'no_pair');
  assert.equal(run([word('CEDAR', 100), word('42', 0)]).reason, 'no_pair');
});

test('label and integer tokens are strict', () => {
  for (const label of ['Cedar', 'CEDAR:', 'CEDARS', 'CED']) {
    assert.equal(run([word(label, 0), word('42', 60)]).pairCount, 0, label);
  }
  for (const number of ['007', '+5', '-5', '1.5', '12,34', '0,123', '42.', 'x42', '\uff14\uff12']) {
    assert.equal(run([word('CEDAR', 0), word(number, 60)]).pairCount, 0, number);
  }
  for (const number of ['0', '42', '1234', '1,234', '12,345,678', ' 42 ']) {
    assert.equal(run([word(' CEDAR ', 0), word(number, 60)]).pairCount, 1, number);
  }
});

test('zero-area boxes are ignored and empty OCR is no_pair', () => {
  assert.equal(run([word('CEDAR', 0), word('42', 60, 0, 0, 20), word('43', 60, 0, 20, 0)]).pairCount, 0);
  assert.deepEqual(run([]), { pairCount: 0, action: 'fallback', reason: 'no_pair' });
});

test('an original first view is kept', () => {
  assert.deepEqual(run([], 'original'), { pairCount: null, action: 'keep', reason: 'original' });
});

test('the pure decision rejects extra fields and invalid input', () => {
  const base = { question: QUESTION, firstKind: 'crop', words: [] };
  for (const extra of ['id', 'gold', 'stratum', 'path']) {
    assert.throws(() => decide({ ...base, [extra]: 'x' }), /decision_input_invalid/);
  }
  assert.throws(() => decide({ ...base, question: 'How many units are listed for OAK?' }), /question_unknown/);
  assert.throws(() => decide({ ...base, question: `${QUESTION} ` }), /question_unknown/);
  assert.throws(() => decide({ ...base, firstKind: 'other' }), /first_kind_unknown/);
  assert.throws(() => decide({ ...base, words: [{ ...word('CEDAR', 0), confidence: 1 }] }), /words_invalid/);
  for (const box of [[0, 0, 1], [0, 0, -1, 1], [0, 0, NaN, 1]]) {
    assert.throws(() => decide({ ...base, words: [{ text: 'CEDAR', box }] }), /words_invalid/);
  }
});

async function fixture(t, mutate = () => {}) {
  const dir = await mkdtemp(path.join(tmpdir(), 'b7-guard-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const imageRoot = path.join(dir, 'prepared');
  const langDir = path.join(dir, 'lang');
  await mkdir(path.join(imageRoot, 'images'), { recursive: true });
  await mkdir(langDir);
  const blank = () => sharp({ create: { width: 200, height: 80, channels: 3, background: 'white' } });
  const jpeg = await blank().jpeg().toBuffer();
  const png = await blank().png().toBuffer();
  await writeFile(path.join(imageRoot, 'images', 'crop.jpg'), jpeg);
  await writeFile(path.join(imageRoot, 'images', 'whole.png'), png);
  await writeFile(path.join(langDir, 'eng.traineddata'), 'fixture-language');
  const view = (kind) => ({
    kind,
    file: kind === 'crop' ? 'images/crop.jpg' : 'images/whole.png',
    sha256: sha(kind === 'crop' ? jpeg : png),
    mime: kind === 'crop' ? 'image/jpeg' : 'image/png',
    width: 200,
    height: 80,
    region: [0, 0, 200, 80],
  });
  const rows = Array.from({ length: 24 }, (_, i) => {
    const shared = { pageId: `p${i}`, sourceSha256: sha(`page-${i}`), original: view('original'), retry: false };
    return [
      { id: `lookup-${i}`, question: QUESTION, ...shared, first: view(i === 0 ? 'original' : 'crop') },
      { id: `broad-${i}`, question: 'Summarize this page.', ...shared, first: view('crop') },
    ];
  }).flat();
  mutate(rows);
  const viewsPath = path.join(imageRoot, 'views.jsonl');
  await writeFile(viewsPath, rows.map((row) => `${JSON.stringify(row)}\n`).join(''));
  const calls = { count: 0 };
  const options = {
    viewsPath,
    imageRoot,
    langDir,
    outPath: path.join(dir, 'decisions.jsonl'),
    langSha256: sha('fixture-language'),
    recognize: async () => {
      calls.count += 1;
      return goodData();
    },
  };
  return { dir, options, calls };
}

test('processing emits 24 stable rows and skips OCR for original-first', async (t) => {
  const { dir, options, calls } = await fixture(t);
  const first = await processViews(options);
  const secondPath = path.join(dir, 'repeat.jsonl');
  const second = await processViews({ ...options, outPath: secondPath });
  const text = await readFile(options.outPath, 'utf8');
  assert.equal(text, await readFile(secondPath, 'utf8'));
  assert.equal(first.outputSha256, sha(text));
  assert.equal(second.outputSha256, first.outputSha256);
  assert.equal(calls.count, 46);
  assert.ok(text.endsWith('\n') && !text.includes('\r'));
  const records = text.trimEnd().split('\n').map((line) => JSON.parse(line));
  assert.equal(records.length, 24);
  assert.deepEqual(Object.keys(records[0]), ['id', 'pageId', 'question', 'sourceSha256', 'firstSha256',
    'firstKind', 'words', 'pairCount', 'action', 'reason']);
  assert.deepEqual([records[0].words, records[0].reason], [[], 'original']);
  assert.deepEqual(records[1].words, [word('CEDAR', 0), word('42', 60, 0, 20, 20)]);
});

test('OCR failures keep the row as an explicit fallback', async (t) => {
  const { options } = await fixture(t);
  const outcomes = [
    () => { throw new Error('ocr_worker_failed'); },
    () => ({ blocks: null }),
    () => ocrData([ocrWord('CEDAR', 0, 0, 201, 20)]),
    () => ocrData([ocrWord('CEDAR', 10, 0, 5, 20)]),
    () => ocrData([ocrWord('CEDAR', -1, 0, 5, 20)]),
    () => ocrData([ocrWord('CEDAR', 0, 0, NaN, 20)]),
    () => ocrData([ocrWord('CEDAR', 201, 0, 201, 20)]),
    () => ocrData([]),
    () => ocrData([ocrWord('CEDAR', 0, 0, 0, 20)]),
  ];
  let call = 0;
  const result = await processViews({ ...options, recognize: async () => (outcomes[call++] ?? goodData)() });
  assert.equal(result.records.length, 24);
  assert.equal(result.ocrErrors, 7);
  for (const record of result.records.slice(1, 8)) {
    assert.deepEqual([record.words, record.pairCount, record.action, record.reason],
      [[], null, 'fallback', 'ocr_error']);
  }
  for (const record of result.records.slice(8, 10)) {
    assert.deepEqual([record.pairCount, record.reason], [0, 'no_pair']);
  }
});

test('data faults abort before OCR and publish nothing', async (t) => {
  const cases = [
    [(rows) => { rows[4].first.sha256 = sha('corrupt'); }, /image_sha_mismatch/],
    [(rows) => { rows[4].first.width = 199; }, /image_size_mismatch/],
    [(rows) => { rows[4].first.mime = 'image/png'; }, /image_mime_mismatch/],
    [(rows) => { rows[4].first.file = '../lang/eng.traineddata'; }, /image_path_invalid/],
    [(rows) => { rows[4].first.file = 'images/missing.jpg'; }, /ENOENT/],
    [(rows) => { rows[4].id = rows[2].id; }, /lookup_duplicate/],
    [(rows) => { rows[4].pageId = rows[2].pageId; }, /lookup_duplicate/],
    [(rows) => { rows.pop(); }, /views_row_count/],
    [(rows) => { rows[4].question = 'How many units are listed for OAK?'; }, /lookup_count/],
    [(rows) => { rows[4].retry = true; }, /lookup_row_invalid/],
  ];
  for (const [mutate, expected] of cases) {
    const { options, calls } = await fixture(t, mutate);
    await assert.rejects(processViews(options), expected);
    await assert.rejects(readFile(options.outPath), { code: 'ENOENT' });
    assert.equal(calls.count, 0);
  }
});

test('the language pin is checked before OCR', async (t) => {
  const { options, calls } = await fixture(t);
  const { langSha256, ...pinned } = options;
  await assert.rejects(processViews(pinned), /language_sha_mismatch/);
  assert.equal(calls.count, 0);
});

test('existing output is never overwritten', async (t) => {
  const { options, calls } = await fixture(t);
  await writeFile(options.outPath, 'keep');
  await assert.rejects(processViews(options), /output_exists/);
  assert.equal(await readFile(options.outPath, 'utf8'), 'keep');
  assert.equal(calls.count, 0);
});

test('concurrent publication has exactly one winner and no temporary files', async (t) => {
  const { dir, options } = await fixture(t);
  const results = await Promise.allSettled([processViews(options), processViews(options)]);
  assert.deepEqual(results.map(({ status }) => status).sort(), ['fulfilled', 'rejected']);
  assert.match(results.find(({ status }) => status === 'rejected').reason.message, /output_exists/);
  assert.deepEqual((await readdir(dir)).filter((name) => name.endsWith('.tmp')), []);
});

test('--only q044 selects the single historical row', async (t) => {
  const { options } = await fixture(t, (rows) => { rows[2].id = 'q044'; });
  const { records } = await processViews({ ...options, only: 'q044' });
  assert.deepEqual(records.map(({ id }) => id), ['q044']);
  await assert.rejects(processViews({ ...options, outPath: `${options.outPath}.other`, only: 'q001' }),
    /only_unsupported/);
});

test('the CLI requires its arguments', () => {
  const script = fileURLToPath(new URL('../tools/b7-lookup-guard.mjs', import.meta.url));
  const child = spawnSync(process.execPath, [script], { encoding: 'utf8' });
  assert.equal(child.status, 1);
  assert.match(child.stderr, /arguments_required/);
});

test('the CLI preload rejects network requests', () => {
  const code = 'fetch(`http://127.0.0.1:9`).catch((error) => console.log(error.message))';
  const child = spawnSync(process.execPath, [`--import=${NETWORK_GUARD}`, '-e', code], { encoding: 'utf8' });
  assert.equal(child.stdout.trim(), 'network_blocked');
});
