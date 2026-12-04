// Offline fixtures only: invented images, invented OCR words and fake OCR.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';
import { NETWORK_GUARD } from '../tools/b7-lookup-guard.mjs';
import {
  ATTEMPT_PRELOAD, CONDITIONS, allowedEnv, createOcr, frozenRules, processBundle, runtimeAssets,
} from '../tools/b7-visible-ocr.mjs';

const CLI = fileURLToPath(new URL('../tools/b7-visible-ocr.mjs', import.meta.url));
const QUESTION = 'How many units are listed for CEDAR?';
const LANGUAGE = Buffer.from('invented language bytes');
const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const LANG_SHA = sha256(LANGUAGE);

const word = (text, x0, y0, x1, y1) => ({ text, bbox: { x0, y0, x1, y1 } });
const ocrData = (words) => ({ blocks: [{ paragraphs: [{ lines: [{ words }] }] }] });
const GOOD = [word('CEDAR', 5, 10, 45, 20), word('12', 55, 10, 70, 20), word('units', 75, 10, 105, 20)];

const image = (format, shade) => sharp({
  create: { width: 120, height: 40, channels: 3, background: { r: shade, g: shade, b: shade } },
})[format]().toBuffer();

async function fixture(t) {
  const root = await mkdtemp(path.join(tmpdir(), 'b7-visible-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const bundle = path.join(root, 'bundle');
  const langDir = path.join(root, 'lang');
  await mkdir(path.join(bundle, 'images'), { recursive: true });
  await mkdir(langDir);
  await writeFile(path.join(langDir, 'eng.traineddata'), LANGUAGE);

  // The same native PNG bytes repeat across ids; zoom and line share one file per id.
  const bytes = {
    natural: await image('jpeg', 250),
    row_native: await image('png', 240),
    row_zoom: await image('png', 230),
  };
  const ids = Array.from({ length: 12 }, (_, i) => sha256(`invented-${i}`).slice(0, 16)).sort();
  const trials = [];
  for (const id of ids) {
    for (const condition of CONDITIONS) {
      const kind = condition === 'row_line' ? 'row_zoom' : condition;
      const file = `images/${id}-${kind}.${kind === 'natural' ? 'jpg' : 'png'}`;
      await writeFile(path.join(bundle, file), bytes[kind]);
      trials.push({
        id, condition, question: QUESTION, firstKind: 'crop', file, sha256: sha256(bytes[kind]),
        width: 120, height: 40, psm: condition === 'row_line' ? 7 : 6,
      });
    }
  }
  const save = (list) => writeFile(path.join(bundle, 'manifest.json'), JSON.stringify({ trials: list }));
  await save(trials);
  const run = (name, extra = {}) => processBundle({
    bundle, langDir, outPath: path.join(root, name), langSha256: LANG_SHA,
    recognize: async () => ocrData(GOOD), ...extra,
  });
  return { root, bundle, langDir, trials, bytes, save, run };
}

test('complete roster is ordered, deterministic and judged by the frozen rules', async (t) => {
  const { root, trials, run } = await fixture(t);
  const modes = [];
  const recognize = async (_, options) => {
    assert.deepEqual(Object.keys(options), ['psm']);
    modes.push(options.psm);
    return ocrData(GOOD);
  };
  const first = await run('one.jsonl', { recognize });
  await run('two.jsonl');
  const text = await readFile(path.join(root, 'one.jsonl'), 'utf8');
  assert.equal(text, await readFile(path.join(root, 'two.jsonl'), 'utf8'));
  assert.equal(first.outputSha256, sha256(text));
  assert.equal(first.ocrCalls, 48);
  assert.equal(first.ocrErrors, 0);
  assert.deepEqual(modes, Array.from({ length: 12 }, () => [6, 6, 6, 7]).flat());

  const rows = text.trim().split('\n').map((line) => JSON.parse(line));
  assert.deepEqual(rows.map((row) => [row.id, row.condition, row.imageSha256]),
    trials.map((trial) => [trial.id, trial.condition, trial.sha256]));
  assert.deepEqual(Object.keys(rows[0]), [
    'id', 'condition', 'imageSha256', 'words', 'legacyAction', 'legacyReason', 'pairCount',
    'contextAction', 'contextReason', 'windowTokens', 'error',
  ]);
  const input = { question: QUESTION, firstKind: 'crop', words: rows[0].words };
  const legacy = frozenRules.decide(input);
  const context = frozenRules.decideContext(input);
  assert.equal(legacy.reason, 'unique_pair');
  for (const row of rows) {
    assert.deepEqual(
      [row.legacyAction, row.legacyReason, row.pairCount, row.contextAction, row.contextReason, row.windowTokens],
      [legacy.action, legacy.reason, legacy.pairCount, context.action, context.reason,
        JSON.parse(JSON.stringify(context.windowTokens))],
    );
    assert.equal(row.error, null);
  }
  assert.deepEqual((await readdir(root)).sort(), ['bundle', 'lang', 'one.jsonl', 'two.jsonl']);
});

test('any invalid input aborts before OCR and publishes nothing', async (t) => {
  const { root, bundle, trials, bytes, save, run } = await fixture(t);
  await writeFile(path.join(bundle, 'images', 'copy.png'), bytes.row_zoom);
  await writeFile(path.join(bundle, 'images', 'wrong.jpg'), bytes.row_native);
  let calls = 0;
  const recognize = async () => { calls += 1; return ocrData(GOOD); };
  const edit = (index, change) => (list) => list.map((trial, i) => (i === index ? { ...trial, ...change } : trial));
  const cases = [
    ['trial_count', (list) => list.slice(0, 47)],
    ['condition_order', (list) => [list[1], list[0], ...list.slice(2)]],
    ['trial_id_order', (list) => [...list.slice(0, 4), ...list.slice(0, 4), ...list.slice(8)]],
    ['trial_id_order', (list) => [...list.slice(4, 8), ...list.slice(0, 4), ...list.slice(8)]],
    ['trial_id_group', edit(1, { id: 'f'.repeat(16) })],
    ['trial_id_invalid', edit(0, { id: 'q003' })],
    ['trial_invalid', edit(0, { gold: '12' })],
    ['question_unknown', edit(0, { question: 'How many?' })],
    ['first_kind_invalid', edit(0, { firstKind: 'original' })],
    ['psm_invalid', edit(3, { psm: 6 })],
    ['psm_invalid', edit(0, { psm: 7 })],
    ['image_path_invalid', edit(0, { file: 'images/../manifest.png' })],
    ['line_zoom_mismatch', edit(47, { file: 'images/copy.png' })],
    ['image_mime_mismatch', edit(45, { file: 'images/wrong.jpg' })],
    ['image_size_mismatch', edit(45, { width: 121 })],
    ['image_sha_mismatch', edit(45, { sha256: '0'.repeat(64) })],
  ];
  for (const [code, change] of cases) {
    await save(change(trials));
    await assert.rejects(run('bad.jsonl', { recognize }), { message: code }, code);
  }
  await save(trials);
  await writeFile(path.join(bundle, 'gold.json'), '{}');
  await assert.rejects(run('bad.jsonl', { recognize }), { message: 'bundle_layout' });
  await rm(path.join(bundle, 'gold.json'));
  await assert.rejects(run(path.join('bundle', 'out.jsonl'), { recognize }), { message: 'output_inside_bundle' });
  assert.equal(calls, 0);
  assert.equal(existsSync(path.join(root, 'bad.jsonl')), false);
});

test('production keeps the language pin', async (t) => {
  const { root, bundle, langDir } = await fixture(t);
  const outPath = path.join(root, 'out.jsonl');
  await assert.rejects(processBundle({ bundle, langDir, outPath }), { message: 'language_sha_mismatch' });
  await assert.rejects(processBundle({ bundle, langDir, outPath, langSha256: LANG_SHA }),
    { message: 'language_pin_override' });
  const child = spawnSync(process.execPath, [CLI, '--bundle', bundle, '--lang-dir', langDir, '--out', outPath],
    { encoding: 'utf8' });
  assert.equal(child.status, 1);
  assert.match(child.stderr, /b7-visible-ocr: language_sha_mismatch/);
  assert.equal(existsSync(outPath), false);
});

test('malformed OCR becomes an explicit fallback row', async (t) => {
  const { run } = await fixture(t);
  const broken = [
    () => ocrData([word('CEDAR', 5, 10, 121, 20)]),
    () => ocrData([word('CEDAR', 5, 10, 45, 41)]),
    () => ocrData([word('CEDAR', -1, 10, 45, 20)]),
    () => ocrData([word('CEDAR', 45, 10, 5, 20)]),
    () => ocrData([word('', 130, 10, 130, 10)]),
    () => ocrData([word('CEDAR', 5, 10, Number.NaN, 20)]),
    () => ocrData([{ text: 'CEDAR' }]),
    () => ocrData([word(7, 5, 10, 45, 20)]),
    () => ({ blocks: null }),
    () => { throw new Error('invented failure'); },
  ];
  let call = 0;
  const recognize = async () => {
    const index = call++;
    if (index < broken.length) return broken[index]();
    return ocrData([...GOOD, word('CEDAR', 5, 10, 5, 20)]);
  };
  const { records, ocrErrors } = await run('out.jsonl', { recognize });
  assert.equal(ocrErrors, broken.length);
  for (const row of records.slice(0, broken.length)) {
    const { id, condition, imageSha256, ...rest } = row;
    assert.deepEqual(rest, {
      words: [], legacyAction: 'fallback', legacyReason: 'ocr_error', pairCount: null,
      contextAction: 'fallback', contextReason: 'ocr_error', windowTokens: [], error: 'ocr_error',
    });
  }
  const kept = records[broken.length];
  assert.equal(kept.error, null);
  assert.equal(kept.words.length, 4);
  assert.deepEqual(kept.words[3].box, [5, 10, 0, 10]);
  assert.equal(kept.pairCount, 1);
});

test('existing and concurrent outputs are never overwritten', async (t) => {
  const { root, run } = await fixture(t);
  await writeFile(path.join(root, 'kept.jsonl'), 'keep');
  await assert.rejects(run('kept.jsonl'), { message: 'output_exists' });
  assert.equal(await readFile(path.join(root, 'kept.jsonl'), 'utf8'), 'keep');

  const results = await Promise.allSettled([run('race.jsonl'), run('race.jsonl')]);
  assert.deepEqual(results.map((result) => result.status).sort(), ['fulfilled', 'rejected']);
  assert.equal(results.find((result) => result.status === 'rejected').reason.message, 'output_exists');

  await assert.rejects(run('blocked.jsonl', { beforePublish: () => { throw new Error('network_attempted'); } }),
    { message: 'network_attempted' });
  assert.deepEqual((await readdir(root)).sort(), ['bundle', 'kept.jsonl', 'lang', 'race.jsonl']);
});

test('each view gets one worker and only PSM 7 sets a parameter', async () => {
  const log = [];
  const createWorker = async (language, oem, options) => {
    log.push(['create', language, oem, options.langPath, options.gzip, options.cacheMethod]);
    return {
      setParameters: async (parameters) => { log.push(['set', parameters]); },
      recognize: async (_, options, output) => {
        log.push(['recognize', options, output]);
        return { data: ocrData(GOOD) };
      },
      terminate: async () => { log.push(['terminate']); },
    };
  };
  const ocr = createOcr(createWorker, 'lang');
  await ocr(Buffer.from('a'), { psm: 6 });
  await ocr(Buffer.from('a'), { psm: 7 });
  const create = ['create', 'eng', 1, 'lang', false, 'none'];
  const recognize = ['recognize', {}, { blocks: true }];
  assert.deepEqual(log, [
    create, recognize, ['terminate'],
    create, ['set', { tessedit_pageseg_mode: '7' }], recognize, ['terminate'],
  ]);
});

const drain = () => new Promise((resolve) => setImmediate(resolve));
const spyWorker = (t, terminate = async () => {}) => ({
  setParameters: t.mock.fn(async () => {}),
  recognize: t.mock.fn(async () => ({ data: {} })),
  terminate: t.mock.fn(terminate),
});
const expectCalls = (worker, terminates, recognizes = 0) => {
  assert.equal(worker.terminate.mock.callCount(), terminates);
  assert.equal(worker.recognize.mock.callCount(), recognizes);
  assert.equal(worker.setParameters.mock.callCount(), 0);
};
const input = Buffer.from('a');

for (const [name, terminate] of [
  ['normal', async () => {}],
  ['sync throw', () => { throw new Error('terminate sync'); }],
  ['async rejection', async () => { throw new Error('terminate async'); }],
]) {
  test(`B7 OCR: worker fulfilled after init timeout is terminated once (${name})`, async (t) => {
    const init = Promise.withResolvers();
    const worker = spyWorker(t, terminate);
    const ocr = createOcr(() => init.promise, 'lang', 1);
    await assert.rejects(ocr(input, { psm: 7 }), /ocr_timeout/);
    init.resolve(worker);
    await drain();
    expectCalls(worker, 1);
  });
}

test('B7 OCR: early errorHandler then fulfilled worker is cleaned up once, late cleanup rejection handled', async (t) => {
  const init = Promise.withResolvers();
  const worker = spyWorker(t, async () => { throw new Error('late cleanup'); });
  const ocr = createOcr((_language, _oem, options) => {
    options.errorHandler();
    return init.promise;
  }, 'lang', 1000);
  await assert.rejects(ocr(input, { psm: 7 }), /ocr_worker_failed/);
  init.resolve(worker);
  await drain();
  expectCalls(worker, 1);
});

test('a late initialization rejection is handled after the deadline', async () => {
  const init = Promise.withResolvers();
  const ocr = createOcr(() => init.promise, 'lang', 1);
  await assert.rejects(ocr(input, { psm: 6 }), /ocr_timeout/);
  init.reject(new Error('init failed late'));
  await drain();
});

test('a synchronous initialization throw after an error callback preserves the thrown error', async () => {
  const failure = new Error('synchronous initialization failure');
  const ocr = createOcr((_language, _oem, options) => {
    options.errorHandler();
    throw failure;
  }, 'lang');
  await assert.rejects(ocr(input, { psm: 6 }), (error) => error === failure);
  await drain();
});

test('B7 OCR: acquired worker that times out in recognize is terminated exactly once', async (t) => {
  const worker = spyWorker(t);
  worker.recognize = t.mock.fn(() => new Promise(() => {}));
  const ocr = createOcr(async () => worker, 'lang', 1);
  await assert.rejects(ocr(input, { psm: 6 }), /ocr_timeout/);
  await drain();
  expectCalls(worker, 1, 1);
});

test('an acquired worker still surfaces its termination failure', async (t) => {
  const failure = new Error('termination failed');
  const worker = spyWorker(t, async () => { throw failure; });
  const ocr = createOcr(async () => worker, 'lang');
  await assert.rejects(ocr(input, { psm: 6 }), (error) => error === failure);
  expectCalls(worker, 1, 1);
});

test('installed OCR assets are present and hashed', async () => {
  const { node, files } = await runtimeAssets();
  assert.equal(node, process.version);
  assert.ok(files['tesseract.js/src/worker-script/constants/defaultParams.js']);
  assert.ok(Object.keys(files).some((name) => name.endsWith('.wasm')));
  assert.ok(Object.values(files).every((hash) => /^[0-9a-f]{64}$/.test(hash)));
});

test('preloads deny and record network attempts, including in worker threads', async (t) => {
  const root = await mkdtemp(path.join(tmpdir(), 'b7-net-test-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const log = path.join(root, 'attempts.log');
  const inner = `
    import net from 'node:net';
    import { parentPort } from 'node:worker_threads';
    let blocked = 0;
    try { new net.Socket().connect(9, '127.0.0.1'); } catch (e) { if (e.message === 'network_blocked') blocked += 1; }
    fetch('http://127.0.0.1:9/').catch((e) => {
      if (e.message === 'network_blocked') blocked += 1;
      parentPort.postMessage(blocked);
    });
  `;
  const script = `
    import { Worker } from 'node:worker_threads';
    new Worker(new URL('data:text/javascript,' + encodeURIComponent(${JSON.stringify(inner)})), { type: 'module' }).on('message', (n) => process.stdout.write(String(n)));
  `;
  const child = spawnSync(process.execPath, [
    `--import=${NETWORK_GUARD}`, `--import=${ATTEMPT_PRELOAD}`, '--input-type=module', '-e', script,
  ], { encoding: 'utf8', env: { ...allowedEnv(process.env), B7_NET_LOG: log } });
  assert.equal(child.status, 0, child.stderr);
  assert.equal(child.stdout, '2');
  assert.equal(await readFile(log, 'utf8'), 'connect\nfetch\n');
});

test('runtime environment is allowlisted', () => {
  assert.deepEqual(allowedEnv({ Path: 'p', TEMP: 't', API_TOKEN: 'x', NODE_OPTIONS: 'y', OMP_THREAD_LIMIT: '8' }),
    { Path: 'p', TEMP: 't', OMP_THREAD_LIMIT: '1' });
});
