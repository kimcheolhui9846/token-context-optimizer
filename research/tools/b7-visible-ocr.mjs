// B7 visible-view replay runner. OCR sees one verified public view; the frozen #182 and #184 rules see
// only the question, the first-view kind and the OCR words. No gold, class or prior path is read here.
import { spawnSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { link, lstat, mkdtemp, readFile, readdir, realpath, rm, stat, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import sharp from 'sharp';
import { ENG_SHA256, NETWORK_GUARD, decide } from './b7-lookup-guard.mjs';

export const CONDITIONS = ['natural', 'row_native', 'row_zoom', 'row_line'];

// Loaded after NETWORK_GUARD: records each attempt, then lets the guard reject it.
export const ATTEMPT_PRELOAD = 'data:text/javascript,' + encodeURIComponent(`
  import net from 'node:net';
  import { appendFileSync } from 'node:fs';
  const record = (kind) => {
    if (process.env.B7_NET_LOG) appendFileSync(process.env.B7_NET_LOG, kind + String.fromCharCode(10));
  };
  const connect = net.Socket.prototype.connect;
  net.Socket.prototype.connect = function (...args) { record('connect'); return connect.apply(this, args); };
  const request = globalThis.fetch;
  globalThis.fetch = async (...args) => { record('fetch'); return request(...args); };
`);

const TRIAL_KEYS = ['id', 'condition', 'question', 'firstKind', 'file', 'sha256', 'width', 'height', 'psm'];
const QUESTION = /^How many units are listed for (CEDAR|MAPLE|BIRCH|ASPEN|ELM|PINE)\?$/;
const ID = /^[0-9a-f]{16}$/;
const SHA256 = /^[0-9a-f]{64}$/;
const FILE = /^images\/(?:[A-Za-z0-9_][A-Za-z0-9._-]*\/)*[A-Za-z0-9_][A-Za-z0-9._-]*\.(?:png|jpe?g)$/;
const ENV_NAMES = new Set(['PATH', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR']);
const LIMITS = { manifestBytes: 1e6, imageBytes: 32e6, langBytes: 64e6, words: 5000, ocrMs: 120000 };

function ensure(condition, code) {
  if (!condition) throw new Error(code);
}

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const isRecord = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const isText = (value) => typeof value === 'string' && value.length > 0;
const isSize = (value) => Number.isInteger(value) && value > 0;
const hasExactKeys = (value, keys) => isRecord(value)
  && Reflect.ownKeys(value).length === keys.length
  && keys.every((key) => Object.hasOwn(value, key));

function isInside(root, target) {
  const relative = path.relative(root, target);
  return relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative);
}

// The frozen #184 rule is imported from the one sibling tool that declares it.
async function loadDecideContext() {
  const self = fileURLToPath(import.meta.url);
  const directory = path.dirname(self);
  const declares = /^export\s+(?:(?:async\s+)?function|const)\s+decideContext\b/m;
  const found = (await readdir(directory))
    .filter((name) => name.endsWith('.mjs'))
    .map((name) => path.join(directory, name))
    .filter((file) => file !== self && declares.test(readFileSync(file, 'utf8')));
  ensure(found.length === 1, 'context_module_unresolved');
  return (await import(pathToFileURL(found[0]).href)).decideContext;
}

const decideContext = await loadDecideContext();
export const frozenRules = Object.freeze({ decide, decideContext });

export function allowedEnv(env) {
  const kept = Object.entries(env).filter(([name]) => ENV_NAMES.has(name.toUpperCase()));
  return { ...Object.fromEntries(kept), OMP_THREAD_LIMIT: '1' };
}

export function validateManifest(manifest) {
  ensure(hasExactKeys(manifest, ['trials']) && Array.isArray(manifest.trials), 'manifest_invalid');
  const { trials } = manifest;
  ensure(trials.length === 48, 'trial_count');
  trials.forEach((trial, index) => {
    ensure(hasExactKeys(trial, TRIAL_KEYS), 'trial_invalid');
    const condition = CONDITIONS[index % CONDITIONS.length];
    ensure(typeof trial.id === 'string' && ID.test(trial.id), 'trial_id_invalid');
    ensure(trial.condition === condition, 'condition_order');
    ensure(typeof trial.question === 'string' && QUESTION.test(trial.question), 'question_unknown');
    ensure(trial.firstKind === 'crop', 'first_kind_invalid');
    ensure(typeof trial.file === 'string' && FILE.test(trial.file), 'image_path_invalid');
    ensure(typeof trial.sha256 === 'string' && SHA256.test(trial.sha256), 'image_sha_invalid');
    ensure(isSize(trial.width) && isSize(trial.height), 'image_size_invalid');
    ensure(trial.psm === (condition === 'row_line' ? 7 : 6), 'psm_invalid');
  });
  for (let start = 0; start < trials.length; start += CONDITIONS.length) {
    const group = trials.slice(start, start + CONDITIONS.length);
    ensure(group.every((trial) => trial.id === group[0].id), 'trial_id_group');
    ensure(start === 0 || trials[start - 1].id < group[0].id, 'trial_id_order');
    ensure(group.every((trial) => trial.question === group[0].question), 'question_mismatch');
    const [, , zoom, line] = group;
    ensure(['file', 'sha256', 'width', 'height'].every((key) => zoom[key] === line[key]), 'line_zoom_mismatch');
  }
  return trials;
}

async function readBounded(file, limit) {
  const info = await stat(file);
  ensure(info.isFile() && info.size <= limit, 'input_file_invalid');
  return readFile(file);
}

async function readImage(root, trial) {
  const file = await realpath(path.resolve(root, trial.file));
  ensure(isInside(path.join(root, 'images'), file), 'image_path_invalid');
  const bytes = await readBounded(file, LIMITS.imageBytes);
  ensure(sha256(bytes) === trial.sha256, 'image_sha_mismatch');
  const metadata = await sharp(bytes).metadata();
  ensure(metadata.format === (trial.file.endsWith('.png') ? 'png' : 'jpeg'), 'image_mime_mismatch');
  ensure(metadata.width === trial.width && metadata.height === trial.height, 'image_size_mismatch');
  return bytes;
}

// Same word extraction as #182. Zero-area words are bounds-checked and kept; the rules ignore them.
function toWords(data, width, height) {
  const list = (value) => {
    ensure(Array.isArray(value), 'ocr_geometry_invalid');
    return value;
  };
  const words = list(data?.blocks).flatMap((block) => list(block?.paragraphs)
    .flatMap((paragraph) => list(paragraph?.lines).flatMap((line) => list(line?.words))));
  ensure(words.length <= LIMITS.words, 'ocr_word_limit');
  return words.map((word) => {
    const { x0, y0, x1, y1 } = word?.bbox ?? {};
    ensure([x0, y0, x1, y1].every(Number.isFinite), 'ocr_geometry_invalid');
    ensure(x0 >= 0 && y0 >= 0 && x1 >= x0 && y1 >= y0 && x1 <= width && y1 <= height, 'ocr_geometry_invalid');
    ensure(typeof word.text === 'string', 'ocr_geometry_invalid');
    return { text: word.text, box: [x0, y0, x1 - x0, y1 - y0] };
  });
}

// One fresh LSTM worker per view. PSM 6 is the 5.1.1 default, so only PSM 7 sets a parameter.
export function createOcr(createWorker, langPath, timeoutMs = LIMITS.ocrMs) {
  return async (bytes, { psm }) => {
    ensure(psm === 6 || psm === 7, 'psm_invalid');
    let fail;
    const failure = new Promise((_, reject) => { fail = reject; });
    // createWorker can report an error and throw before the race is installed.
    void failure.catch(() => {});
    const timer = setTimeout(() => fail(new Error('ocr_timeout')), timeoutMs);
    let initialization;
    let worker;
    try {
      initialization = Promise.resolve(createWorker('eng', 1, {
        langPath, gzip: false, cacheMethod: 'none',
        errorHandler: () => fail(new Error('ocr_worker_failed')),
      }));
      worker = await Promise.race([initialization, failure]);
      if (psm === 7) {
        await Promise.race([worker.setParameters({ tessedit_pageseg_mode: '7' }), failure]);
      }
      const { data } = await Promise.race([worker.recognize(bytes, {}, { blocks: true }), failure]);
      return data;
    } finally {
      clearTimeout(timer);
      if (worker) {
        await worker.terminate();
      } else if (initialization) {
        // Release a late worker without delaying the caller's failure.
        void initialization.then((lateWorker) => lateWorker.terminate()).catch(() => {});
      }
    }
  };
}

// Version check and hashes of the installed OCR code, taken before any OCR pass.
export async function runtimeAssets() {
  const require = createRequire(import.meta.url);
  const packageFile = require.resolve('tesseract.js/package.json');
  ensure(require(packageFile).version === '5.1.1', 'tesseract_version_mismatch');
  const library = path.dirname(packageFile);
  const core = path.dirname(createRequire(packageFile).resolve('tesseract.js-core/package.json'));
  const coreFiles = (await readdir(core)).filter((name) => /^tesseract-core.*\.(?:js|wasm)$/.test(name));
  ensure(coreFiles.some((name) => name.endsWith('.js')) && coreFiles.some((name) => name.endsWith('.wasm')),
    'runtime_asset_missing');
  const scripts = [];
  for (const folder of ['src/worker-script', 'src/worker/node']) {
    const names = await readdir(path.join(library, folder), { recursive: true });
    scripts.push(...names.filter((name) => name.endsWith('.js'))
      .map((name) => `${folder}/${name.split(path.sep).join('/')}`));
  }
  const research = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  const assets = [
    ...['package.json', ...scripts].map((name) => [`tesseract.js/${name}`, path.join(library, name)]),
    ...['package.json', ...coreFiles].map((name) => [`tesseract.js-core/${name}`, path.join(core, name)]),
    ...[['research/package-lock.json', path.join(research, 'package-lock.json')],
      ['package-lock.json', path.join(research, '..', 'package-lock.json')]].filter(([, file]) => existsSync(file)),
  ].sort(([a], [b]) => (a < b ? -1 : 1));
  const files = {};
  for (const [name, file] of assets) files[name] = sha256(await readFile(file));
  return { node: process.version, files };
}

async function assertAbsent(file) {
  try {
    await lstat(file);
  } catch (error) {
    if (error.code === 'ENOENT') return;
    throw error;
  }
  throw new Error('output_exists');
}

// A hard link publishes the complete file and fails if the name already exists.
async function publishExclusive(file, text) {
  const temporary = `${file}.${randomUUID()}.tmp`;
  try {
    await writeFile(temporary, text, { encoding: 'utf8', flag: 'wx' });
    await link(temporary, file);
  } catch (error) {
    if (error.code === 'EEXIST') throw new Error('output_exists');
    throw error;
  } finally {
    await rm(temporary, { force: true });
  }
}

function judge(question, firstKind, words) {
  const legacy = decide({ question, firstKind, words });
  const context = decideContext({ question, firstKind, words });
  ensure(isText(context?.action) && isText(context.reason) && context.windowTokens !== undefined,
    'context_result_invalid');
  return {
    legacyAction: legacy.action, legacyReason: legacy.reason, pairCount: legacy.pairCount,
    contextAction: context.action, contextReason: context.reason, windowTokens: context.windowTokens,
  };
}

const OCR_FAILURE = () => ({
  legacyAction: 'fallback', legacyReason: 'ocr_error', pairCount: null,
  contextAction: 'fallback', contextReason: 'ocr_error', windowTokens: [],
});

// recognize and langSha256 exist for offline fixtures; the CLI never sets them.
export async function processBundle({
  bundle, langDir, outPath, recognize, langSha256 = ENG_SHA256, beforePublish = () => {},
}) {
  ensure([bundle, langDir, outPath].every(isText), 'arguments_required');
  ensure(recognize !== undefined || langSha256 === ENG_SHA256, 'language_pin_override');
  await assertAbsent(outPath);
  const langPath = path.resolve(langDir);
  const language = await readBounded(path.join(langPath, 'eng.traineddata'), LIMITS.langBytes);
  ensure(sha256(language) === langSha256, 'language_sha_mismatch');

  const root = await realpath(bundle);
  ensure((await readdir(root)).sort().join('|') === 'images|manifest.json', 'bundle_layout');
  ensure(!isInside(root, await realpath(path.dirname(path.resolve(outPath)))), 'output_inside_bundle');
  const manifest = await readBounded(path.join(root, 'manifest.json'), LIMITS.manifestBytes);
  const trials = validateManifest(JSON.parse(manifest.toString('utf8')));

  // Verify every input before the first OCR pass so data faults never become policy outcomes.
  const verified = [];
  for (const trial of trials) verified.push({ trial, bytes: await readImage(root, trial) });

  let runtime = null;
  let ocr = recognize;
  if (ocr === undefined) {
    runtime = await runtimeAssets();
    const { createWorker } = createRequire(import.meta.url)('tesseract.js');
    ocr = createOcr(createWorker, langPath);
  }

  const records = [];
  let ocrErrors = 0;
  for (const { trial, bytes } of verified) {
    const { id, condition, question, firstKind, width, height, psm } = trial;
    let words = [];
    let error = null;
    try {
      words = toWords(await ocr(bytes, { psm }), width, height);
    } catch {
      error = 'ocr_error';
      ocrErrors += 1;
    }
    const outcome = error ? OCR_FAILURE() : judge(question, firstKind, words);
    records.push({ id, condition, imageSha256: trial.sha256, words, ...outcome, error });
  }
  const text = records.map((record) => `${JSON.stringify(record)}\n`).join('');
  await beforePublish();
  await publishExclusive(outPath, text);
  return { records, outputSha256: sha256(text), ocrCalls: verified.length, ocrErrors, runtime };
}

async function main(args) {
  const { values } = parseArgs({
    args,
    options: Object.fromEntries(['bundle', 'lang-dir', 'out'].map((name) => [name, { type: 'string' }])),
  });
  const log = process.env.B7_NET_LOG;
  const attempts = () => (existsSync(log) ? readFileSync(log, 'utf8').split('\n').filter(Boolean).length : 0);
  const { records, outputSha256, ocrCalls, ocrErrors, runtime } = await processBundle({
    bundle: values.bundle,
    langDir: values['lang-dir'],
    outPath: values.out,
    beforePublish: () => ensure(attempts() === 0, 'network_attempted'),
  });
  console.error(JSON.stringify({
    rows: records.length, ocrCalls, ocrErrors, networkAttempts: attempts(), outputSha256, runtime,
  }));
}

const script = fileURLToPath(import.meta.url);
if (process.argv[1] && path.relative(path.resolve(process.argv[1]), script) === '') {
  const flags = [`--import=${NETWORK_GUARD}`, `--import=${ATTEMPT_PRELOAD}`];
  if (!flags.every((flag) => process.execArgv.includes(flag)) || !process.env.B7_NET_LOG) {
    // Restart with the network deny preloads and an allowlisted environment.
    const logDir = await mkdtemp(path.join(tmpdir(), 'b7-net-'));
    let status = 1;
    try {
      const child = spawnSync(process.execPath, [...flags, script, ...process.argv.slice(2)], {
        stdio: 'inherit',
        env: { ...allowedEnv(process.env), B7_NET_LOG: path.join(logDir, 'attempts.log') },
      });
      status = child.status ?? 1;
    } finally {
      await rm(logDir, { recursive: true, force: true });
    }
    process.exit(status);
  }
  // Windows adds profile variables to child processes, so drop them again here.
  const kept = { ...allowedEnv(process.env), B7_NET_LOG: process.env.B7_NET_LOG };
  for (const name of Object.keys(process.env)) {
    if (!Object.hasOwn(kept, name)) delete process.env[name];
  }
  Object.assign(process.env, kept);
  // Explicit exit: a worker that failed during start-up must not keep the CLI alive.
  main(process.argv.slice(2)).then(
    () => process.exit(0),
    (error) => {
      console.error(`b7-visible-ocr: ${error.message}`);
      process.exit(1);
    },
  );
}
