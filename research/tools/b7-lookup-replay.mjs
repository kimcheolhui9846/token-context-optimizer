// B7 lookup replay with the same decisions and cleanup for late OCR workers.
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { NETWORK_GUARD, processViews as processFrozenViews } from './b7-lookup-guard.mjs';
import { createOcr } from './b7-visible-ocr.mjs';

const require = createRequire(import.meta.url);

function loadPinnedWorkerFactory() {
  try {
    if (require('tesseract.js/package.json').version === '5.1.1') {
      return require('tesseract.js').createWorker;
    }
  } catch {
    // The frozen runner reports dependency errors after validating the inputs.
  }
}

export async function processViews({
  viewsPath, imageRoot, langDir, outPath, only, recognize, langSha256,
}) {
  const input = { viewsPath, imageRoot, langDir, outPath, only, recognize, langSha256 };
  if (recognize != null) return processFrozenViews(input);

  const createWorker = loadPinnedWorkerFactory();
  // Let the frozen runner report unsupported versions in its usual order.
  if (typeof createWorker !== 'function') return processFrozenViews(input);

  let ocr;
  return processFrozenViews({
    ...input,
    recognize(bytes) {
      ocr ??= createOcr(createWorker, path.resolve(langDir));
      return ocr(bytes, { psm: 6 });
    },
  });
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
  // The runner may still have a pending external worker initialization.
  main(process.argv.slice(2)).then(
    () => process.exit(0),
    (error) => {
      console.error(`b7-lookup-guard: ${error.message}`);
      process.exit(1);
    },
  );
}
