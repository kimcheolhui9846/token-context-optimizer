// B7 lookup fallback guard (Tier E pilot). The decision sees only the question, the first-view kind and its OCR words.
import { spawnSync } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { link, lstat, readFile, realpath, rm, stat, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import sharp from 'sharp';

export const ENG_SHA256 = '5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747';
// Preloaded into the CLI process and inherited by its OCR worker threads.
export const NETWORK_GUARD = 'data:text/javascript,' + encodeURIComponent(`
  import net from 'node:net';
  const blocked = () => { throw new Error('network_blocked'); };
  net.Socket.prototype.connect = blocked;
  globalThis.fetch = async () => blocked();
`);

const QUESTION = /^How many units are listed for (CEDAR|MAPLE|BIRCH|ASPEN|ELM|PINE)\?$/;
const NUMBER = /^(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)$/;
const SHA256 = /^[0-9a-f]{64}$/;
const FIRST_KINDS = ['crop', 'original'];
const FORMATS = new Map([['image/jpeg', 'jpeg'], ['image/png', 'png']]);
const LIMITS = { viewsBytes: 32e6, imageBytes: 32e6, langBytes: 64e6, words: 5000, ocrMs: 120000 };

function ensure(condition, code) {
  if (!condition) throw new Error(code);
}

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const isRecord = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const isText = (value) => typeof value === 'string' && value.length > 0;
const hasExactKeys = (value, keys) => isRecord(value)
  && Reflect.ownKeys(value).length === keys.length
  && keys.every((key) => Object.hasOwn(value, key));
const isBox = (box) => Array.isArray(box) && box.length === 4
  && [0, 1, 2, 3].every((i) => Number.isFinite(box[i]) && box[i] >= 0);

function isPair(label, number) {
  const [, labelTop, , labelHeight] = label.box;
  const [numberLeft, numberTop, , numberHeight] = number.box;
  const overlap = Math.min(labelTop + labelHeight, numberTop + numberHeight) - Math.max(labelTop, numberTop);
  return numberLeft >= label.box[0] + label.box[2] && overlap * 2 >= Math.min(labelHeight, numberHeight);
}

export function decide(input) {
  ensure(hasExactKeys(input, ['question', 'firstKind', 'words']), 'decision_input_invalid');
  const { question, firstKind, words } = input;
  const target = typeof question === 'string' ? QUESTION.exec(question)?.[1] : undefined;
  ensure(target, 'question_unknown');
  ensure(FIRST_KINDS.includes(firstKind), 'first_kind_unknown');
  ensure(Array.isArray(words) && words.every((word) => hasExactKeys(word, ['text', 'box'])
    && typeof word.text === 'string' && isBox(word.box)), 'words_invalid');
  if (firstKind === 'original') return { pairCount: null, action: 'keep', reason: 'original' };

  const visible = words.filter(({ box }) => box[2] > 0 && box[3] > 0);
  const labels = visible.filter(({ text }) => text.trim() === target);
  const numbers = visible.filter(({ text }) => NUMBER.test(text.trim()));
  let pairCount = 0;
  for (const label of labels) {
    for (const number of numbers) if (isPair(label, number)) pairCount += 1;
  }
  if (pairCount === 1) return { pairCount, action: 'keep', reason: 'unique_pair' };
  return { pairCount, action: 'fallback', reason: pairCount === 0 ? 'no_pair' : 'multiple_pairs' };
}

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
    const box = [x0, y0, x1 - x0, y1 - y0];
    ensure(typeof word.text === 'string' && isBox(box), 'ocr_geometry_invalid');
    ensure(x1 <= width && y1 <= height, 'ocr_geometry_invalid');
    return { text: word.text, box };
  });
}

async function readBounded(file, limit) {
  const info = await stat(file);
  ensure(info.isFile() && info.size <= limit, 'input_file_invalid');
  return readFile(file);
}

function selectLookups(text, only) {
  const rows = text.split(/\r?\n/).filter((line) => line.trim()).map((line) => JSON.parse(line));
  ensure(rows.every((row) => isRecord(row) && typeof row.question === 'string'), 'views_row_invalid');
  let selected;
  if (only === undefined) {
    ensure(rows.length === 48, 'views_row_count');
    selected = rows.filter((row) => QUESTION.test(row.question));
    ensure(selected.length === 24, 'lookup_count');
    for (const key of ['id', 'pageId', 'sourceSha256']) {
      ensure(new Set(selected.map((row) => row[key])).size === selected.length, 'lookup_duplicate');
    }
    const ids = new Set(selected.map((row) => row.id));
    ensure(rows.filter((row) => ids.has(row.id)).length === selected.length, 'lookup_duplicate');
  } else {
    ensure(only === 'q044', 'only_unsupported');
    selected = rows.filter((row) => row.id === only);
    ensure(selected.length === 1, 'lookup_count');
  }
  for (const row of selected) {
    const { first } = row;
    ensure(isText(row.id) && isText(row.pageId) && QUESTION.test(row.question) && SHA256.test(row.sourceSha256)
      && row.retry === false && isRecord(row.original) && isRecord(first), 'lookup_row_invalid');
    ensure(FIRST_KINDS.includes(first.kind) && isText(first.file) && SHA256.test(first.sha256)
      && FORMATS.has(first.mime) && Number.isInteger(first.width) && first.width > 0
      && Number.isInteger(first.height) && first.height > 0, 'lookup_first_invalid');
  }
  return selected;
}

// Only the first view is ever opened; the original entry and source page are never read.
async function readFirstImage(root, first) {
  ensure(!path.isAbsolute(first.file), 'image_path_invalid');
  const file = await realpath(path.resolve(root, first.file));
  const relative = path.relative(root, file);
  ensure(relative && relative !== '..' && !relative.startsWith(`..${path.sep}`) && !path.isAbsolute(relative),
    'image_path_invalid');
  const bytes = await readBounded(file, LIMITS.imageBytes);
  ensure(sha256(bytes) === first.sha256, 'image_sha_mismatch');
  const metadata = await sharp(bytes).metadata();
  ensure(metadata.format === FORMATS.get(first.mime), 'image_mime_mismatch');
  ensure(metadata.width === first.width && metadata.height === first.height, 'image_size_mismatch');
  return bytes;
}

// Same worker settings as B7 (LSTM only, default page segmentation); a fresh worker per crop.
function createTesseractOcr(langPath) {
  const require = createRequire(import.meta.url);
  ensure(require('tesseract.js/package.json').version === '5.1.1', 'tesseract_version_mismatch');
  const { createWorker } = require('tesseract.js');
  return async (bytes) => {
    let fail;
    const failure = new Promise((_, reject) => { fail = reject; });
    const timer = setTimeout(() => fail(new Error('ocr_timeout')), LIMITS.ocrMs);
    let worker;
    try {
      worker = await Promise.race([
        createWorker('eng', 1, {
          langPath, gzip: false, cacheMethod: 'none',
          errorHandler: () => fail(new Error('ocr_worker_failed')),
        }),
        failure,
      ]);
      const { data } = await Promise.race([worker.recognize(bytes, {}, { blocks: true }), failure]);
      return data;
    } finally {
      clearTimeout(timer);
      await worker?.terminate();
    }
  };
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

// recognize and langSha256 exist for offline fixtures; the CLI never sets them.
export async function processViews({
  viewsPath, imageRoot, langDir, outPath, only, recognize, langSha256 = ENG_SHA256,
}) {
  ensure([viewsPath, imageRoot, langDir, outPath].every(isText), 'arguments_required');
  await assertAbsent(outPath);
  const langPath = path.resolve(langDir);
  const language = await readBounded(path.join(langPath, 'eng.traineddata'), LIMITS.langBytes);
  ensure(sha256(language) === langSha256, 'language_sha_mismatch');
  const lookups = selectLookups((await readBounded(viewsPath, LIMITS.viewsBytes)).toString('utf8'), only);
  const root = await realpath(imageRoot);

  // Verify every input before the first OCR pass so data faults never become policy outcomes.
  const verified = [];
  for (const row of lookups) verified.push({ row, bytes: await readFirstImage(root, row.first) });

  const ocr = recognize ?? createTesseractOcr(langPath);
  const records = [];
  let ocrCalls = 0;
  let ocrErrors = 0;
  for (const { row, bytes } of verified) {
    const { id, pageId, question, sourceSha256, first } = row;
    let words = [];
    let failed = false;
    if (first.kind === 'crop') {
      ocrCalls += 1;
      try {
        words = toWords(await ocr(bytes), first.width, first.height);
      } catch {
        failed = true;
        ocrErrors += 1;
      }
    }
    const { pairCount, action, reason } = failed
      ? { pairCount: null, action: 'fallback', reason: 'ocr_error' }
      : decide({ question, firstKind: first.kind, words });
    records.push({
      id, pageId, question, sourceSha256, firstSha256: first.sha256, firstKind: first.kind,
      words, pairCount, action, reason,
    });
  }
  const text = records.map((record) => `${JSON.stringify(record)}\n`).join('');
  await publishExclusive(outPath, text);
  return { records, outputSha256: sha256(text), ocrCalls, ocrErrors };
}

async function main(args) {
  const { values } = parseArgs({
    args,
    options: Object.fromEntries(['views', 'image-root', 'lang-dir', 'out', 'only']
      .map((name) => [name, { type: 'string' }])),
  });
  const started = performance.now();
  const { records, outputSha256, ocrCalls, ocrErrors } = await processViews({
    viewsPath: values.views,
    imageRoot: values['image-root'],
    langDir: values['lang-dir'],
    outPath: values.out,
    only: values.only,
  });
  const elapsedMs = Math.round(performance.now() - started);
  console.error(JSON.stringify({ rows: records.length, ocrCalls, ocrErrors, outputSha256, elapsedMs }));
}

const script = fileURLToPath(import.meta.url);
if (process.argv[1] && path.relative(path.resolve(process.argv[1]), script) === '') {
  const guard = `--import=${NETWORK_GUARD}`;
  if (!process.execArgv.includes(guard)) {
    const child = spawnSync(process.execPath, [...process.execArgv, guard, script, ...process.argv.slice(2)],
      { stdio: 'inherit' });
    process.exit(child.status ?? 1);
  }
  // Explicit exit: a worker that failed during start-up must not keep the CLI alive.
  main(process.argv.slice(2)).then(
    () => process.exit(0),
    (error) => {
      console.error(`b7-lookup-guard: ${error.message}`);
      process.exit(1);
    },
  );
}
