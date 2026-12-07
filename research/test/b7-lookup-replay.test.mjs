import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { processViews } from '../tools/b7-lookup-replay.mjs';

const require = createRequire(import.meta.url);
const tesseract = require('tesseract.js');
const tesseractPkg = require('tesseract.js/package.json');

const PREPARED = fileURLToPath(new URL('../results/b7-lookup-guard/prepared/', import.meta.url));
const FAKE_LANG_BYTES = Buffer.from('fake eng.traineddata bytes for lifecycle tests');

const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');
const drain = () => new Promise((resolve) => setImmediate(resolve));
const exists = (p) => fs.access(p).then(() => true, () => false);
const findHandler = (args) =>
  args.find((a) => a && typeof a === 'object' && typeof a.errorHandler === 'function')?.errorHandler;

async function makeEnv(t, { withLang = true, langSha256 = sha256(FAKE_LANG_BYTES) } = {}) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'b7-lookup-replay-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  if (withLang) await fs.writeFile(path.join(dir, 'eng.traineddata'), FAKE_LANG_BYTES);
  const outPath = path.join(dir, 'out.jsonl');
  return {
    outPath,
    options: { only: 'q044', viewsPath: path.join(PREPARED, 'views.jsonl'), imageRoot: PREPARED, langDir: dir, langSha256, outPath },
  };
}

function makeWorker({ recognize, terminate } = {}) {
  const calls = { recognize: 0, recognizeArgs: [], setParameters: 0, terminate: 0 };
  const worker = {
    async recognize(...args) {
      calls.recognize += 1;
      calls.recognizeArgs.push(args);
      if (recognize) throw recognize;
      return { data: { blocks: [] } };
    },
    async setParameters() {
      calls.setParameters += 1;
    },
    async terminate() {
      calls.terminate += 1;
      return terminate?.();
    },
  };
  return { worker, calls };
}

function trackUnhandled(t) {
  const seen = [];
  const listener = (reason) => seen.push(reason);
  process.on('unhandledRejection', listener);
  t.after(() => process.off('unhandledRejection', listener));
  return seen;
}

const scenarios = [
  { trigger: 'errorHandler', rejectTerminate: false },
  { trigger: 'errorHandler', rejectTerminate: true },
  { trigger: 'timeout', rejectTerminate: false },
  { trigger: 'timeout', rejectTerminate: true },
];

for (const { trigger, rejectTerminate } of scenarios) {
  test(`late worker after ${trigger} is terminated once (terminate rejects: ${rejectTerminate})`, async (t) => {
    const env = await makeEnv(t);
    const unhandled = trackUnhandled(t);
    const { worker, calls } = makeWorker({
      terminate: rejectTerminate ? async () => { throw new Error('late terminate failure'); } : undefined,
    });
    const late = Promise.withResolvers();
    const started = Promise.withResolvers();
    let handler;
    t.mock.method(tesseract, 'createWorker', (...args) => {
      handler = findHandler(args);
      started.resolve();
      return late.promise;
    });
    if (trigger === 'timeout') t.mock.timers.enable({ apis: ['setTimeout'] });

    let settled = false;
    const run = processViews(env.options).finally(() => { settled = true; });
    await started.promise;
    assert.equal(typeof handler, 'function', 'createWorker must receive an errorHandler option');

    if (trigger === 'timeout') {
      t.mock.timers.tick(119999);
      await drain();
      assert.equal(settled, false, 'must stay pending before 120000ms');
      t.mock.timers.tick(1);
    } else {
      handler(new Error('simulated worker error'));
    }
    const result = await run;

    assert.equal(result.records[0].reason, 'ocr_error');
    assert.equal(result.ocrErrors, 1);
    assert.equal(calls.terminate, 0);

    late.resolve(worker);
    await drain();

    assert.equal(calls.terminate, 1, 'late worker must be terminated exactly once');
    assert.equal(calls.recognize, 0, 'late worker must never recognize');
    assert.equal(calls.setParameters, 0);
    assert.deepEqual(unhandled, []);
  });
}

test('success path awaits normal termination before publishing output', async (t) => {
  const env = await makeEnv(t);
  const termination = Promise.withResolvers();
  const terminateCalled = Promise.withResolvers();
  const { worker, calls } = makeWorker({
    terminate: () => {
      terminateCalled.resolve();
      return termination.promise;
    },
  });
  const create = t.mock.method(tesseract, 'createWorker', async () => worker);

  let settled = false;
  const run = processViews(env.options).finally(() => { settled = true; });
  await terminateCalled.promise;
  await drain();

  assert.equal(settled, false, 'processViews must wait for terminate');
  assert.equal(await exists(env.outPath), false, 'output must not be published before terminate resolves');

  termination.resolve();
  const result = await run;

  const [lang, engine, options] = create.mock.calls[0].arguments;
  assert.equal(create.mock.callCount(), 1);
  assert.equal(lang, 'eng');
  assert.equal(engine, 1);
  assert.equal(options.gzip, false);
  assert.equal(options.cacheMethod, 'none');
  assert.equal(options.langPath, env.options.langDir);
  assert.equal(typeof options.errorHandler, 'function');
  assert.equal(calls.recognize, 1);
  assert.ok(Buffer.isBuffer(calls.recognizeArgs[0][0]), 'recognize must receive an image buffer');
  assert.deepEqual(calls.recognizeArgs[0].slice(1), [{}, { blocks: true }]);
  assert.equal(calls.setParameters, 0);
  assert.equal(calls.terminate, 1);
  assert.equal(result.records[0].reason, 'no_pair');
  assert.equal(result.ocrErrors, 0);
  assert.equal(await exists(env.outPath), true);
});

test('recognize failure still terminates and yields ocr_error', async (t) => {
  const env = await makeEnv(t);
  const { worker, calls } = makeWorker({ recognize: new Error('simulated recognize failure') });
  t.mock.method(tesseract, 'createWorker', async () => worker);

  const result = await processViews(env.options);

  assert.equal(result.records[0].reason, 'ocr_error');
  assert.equal(result.ocrErrors, 1);
  assert.equal(calls.recognize, 1);
  assert.equal(calls.terminate, 1);
});

const fatalCases = [
  {
    name: 'tesseract version mismatch',
    regex: /^tesseract_version_mismatch$/,
    env: {},
    setup: (t) => {
      const original = tesseractPkg.version;
      tesseractPkg.version = '0.0.0-mismatch';
      t.after(() => { tesseractPkg.version = original; });
    },
  },
  { name: 'invalid language checksum', regex: /^language_sha_mismatch$/, env: { langSha256: sha256(Buffer.from('other bytes')) } },
  { name: 'missing language file', regex: /ENOENT.*eng\.traineddata/, env: { withLang: false } },
];

for (const { name, regex, env: envOptions, setup } of fatalCases) {
  test(`${name} is fatal before OCR with no output`, async (t) => {
    const env = await makeEnv(t, envOptions);
    setup?.(t);
    const create = t.mock.method(tesseract, 'createWorker', async () => makeWorker().worker);

    await assert.rejects(processViews(env.options), (err) => {
      assert.match(String(err?.message ?? err), regex);
      return true;
    });

    assert.equal(create.mock.callCount(), 0, 'no worker may be created');
    assert.equal(await exists(env.outPath), false);
  });
}
