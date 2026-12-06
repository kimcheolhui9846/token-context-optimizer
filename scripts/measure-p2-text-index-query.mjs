#!/usr/bin/env node
// Offline, bounded baseline-vs-candidate comparison for the P2 text index/query change.
//
// node scripts/measure-p2-text-index-query.mjs \
//   --baseline <compiled baseline artifacts.js> --candidate <compiled candidate artifacts.js> \
//   --baseline-server <baseline MCP stdio server.js> --candidate-server <candidate MCP stdio server.js> \
//   --out <new result.json> [--structure-only | --memory-only | --timing-only | --all]
//
// Modes (default --all; at most one). --baseline/--candidate are needed for memory and timing,
// --baseline-server/--candidate-server for structure.
//   --structure-only  both real MCP stdio servers call index_artifact on a 100000-line file
//                     (cwd and TCO_ALLOWED_ROOTS set, lineCount asserted). After 3 gc a heap snapshot
//                     counts object nodes that have all five record edges
//                     {line,startByte,endByte,text,delimiter}; one positive marked sentinel is
//                     required and subtracted. Pass: baseline >= 100000 and candidate < 100.
//   --memory-only     5 fresh --expose-gc process pairs; delta heapUsed+external after index (3 gc
//                     each read). Pass: median candidate delta <= 75% of median baseline delta.
//   --timing-only     one warmed process, 4 scenarios (few-line unique on an 80-line file, the other
//                     three on 17000 lines), 30 ABBA blocks of >= 10 ms batches, nearest-rank stats.
//                     A/A runs first and the comparison is collected only for a valid A/A
//                     (median diff <= 10%, p95 diff <= 20%; up to 3 attempts when inconclusive).
//                     Query, summary and index metadata must be identical for both file sizes.
//                     Pass: controls within +15% median / +25% p95; repeated-terms median >= 15% faster.
//
// Exit codes: 0 pass, 1 a check failed / was inconclusive, 2 usage or internal error. The result
// JSON is written (exclusive create) in every case that gets past argument validation.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const WORKER = join(dirname(fileURLToPath(import.meta.url)), 'measure-p2-text-worker.mjs');

const STRUCTURE_LINES = 100_000;
const MEMORY_LINES = 100_000;
const MEMORY_PAIRS = 5;
const TIMING_LINES = 17_000;
const TIMING_BLOCKS = 30;
const MIN_BATCH_MS = 10;
const MAX_TIMING_ATTEMPTS = 3;

const MODES = new Set(['--structure-only', '--memory-only', '--timing-only', '--all']);
const VALUE_FLAGS = new Set(['--baseline', '--candidate', '--baseline-server', '--candidate-server', '--out']);

function usage(message) {
  console.error(`${message}\nusage: measure-p2-text-index-query.mjs --baseline <js> --candidate <js> --baseline-server <js> --candidate-server <js> --out <new json> [--structure-only|--memory-only|--timing-only|--all]`);
  process.exit(2);
}

function parseArgs(argv) {
  const options = {};
  const modes = [];
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (MODES.has(arg)) modes.push(arg);
    else if (VALUE_FLAGS.has(arg) && i + 1 < argv.length) options[arg.slice(2)] = argv[++i];
    else usage(`unknown or incomplete argument: ${arg}`);
  }
  if (modes.length > 1) usage('at most one mode flag');
  const mode = (modes[0] ?? '--all').slice(2).replace('-only', '');
  const needed = ['out'];
  if (mode !== 'structure') needed.push('baseline', 'candidate');
  if (mode === 'all' || mode === 'structure') needed.push('baseline-server', 'candidate-server');
  for (const key of needed) if (!options[key]) usage(`--${key} is required`);
  const paths = { out: resolve(options.out) };
  for (const key of ['baseline', 'candidate', 'baseline-server', 'candidate-server']) {
    if (!options[key]) continue;
    paths[key] = resolve(options[key]);
    if (!existsSync(paths[key])) usage(`${key} file not found`);
  }
  if (existsSync(paths.out)) usage('--out must be a new file');
  return { mode, paths };
}

// ---------------------------------------------------------------- child processes

/** Fresh, minimal child environment; TEMP/TMP point to the private directory. */
function sanitizedEnv(privateDir) {
  const env = { TEMP: privateDir, TMP: privateDir, TMPDIR: privateDir, LC_ALL: 'C', LANG: 'C', TZ: 'UTC' };
  for (const key of ['SystemRoot', 'windir']) if (process.env[key]) env[key] = process.env[key];
  return env;
}

function runWorker(privateDir, task, { exposeGc = false, timeoutMs = 300_000 } = {}) {
  const flags = ['--max-old-space-size=4096', ...(exposeGc ? ['--expose-gc'] : [])];
  const run = spawnSync(process.execPath, [...flags, WORKER, JSON.stringify(task)], {
    env: sanitizedEnv(privateDir),
    encoding: 'utf8',
    timeout: timeoutMs,
    maxBuffer: 64 * 1024 * 1024,
    windowsHide: true,
  });
  const lastLine = (run.stdout ?? '').trim().split('\n').filter(Boolean).pop();
  try {
    return JSON.parse(lastLine);
  } catch {
    const reason = run.error?.message ?? (run.stderr ?? '').trim().slice(-300);
    return { ok: false, error: `worker produced no result (status ${run.status}): ${reason}` };
  }
}

/** Median (lower middle for even counts) of the values. */
const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor((xs.length - 1) / 2)];

// ---------------------------------------------------------------- checks

function structureCheck({ paths }, dir) {
  const task = (role) => runWorker(dir, { task: 'structure', role, serverPath: paths[`${role}-server`], lineCount: STRUCTURE_LINES }, { timeoutMs: 600_000 });
  const baseline = task('baseline');
  const candidate = task('candidate');
  return {
    rule: { baselineAtLeast: STRUCTURE_LINES, candidateBelow: 100, sentinel: 'one positive marked control subtracted' },
    baseline,
    candidate,
    pass: Boolean(baseline.ok && baseline.recordObjects >= STRUCTURE_LINES && candidate.ok && candidate.recordObjects < 100),
  };
}

function memoryCheck({ paths }, dir) {
  const fixture = runWorker(dir, { task: 'memory-fixture', dir, lineCount: MEMORY_LINES });
  if (!fixture.ok) return { pass: false, status: 'invalid-fixture', error: fixture.error };
  const pairs = [];
  for (let k = 0; k < MEMORY_PAIRS; k++) {
    const roles = k % 2 === 0 ? ['baseline', 'candidate'] : ['candidate', 'baseline']; // balance order
    const pair = {};
    for (const role of roles) {
      pair[role] = runWorker(dir, { task: 'memory', role, modulePath: paths[role], path: fixture.path, bytes: fixture.bytes, lineCount: MEMORY_LINES }, { exposeGc: true, timeoutMs: 120_000 });
    }
    pairs.push(pair);
  }
  const usable = pairs.every((p) => [p.baseline, p.candidate].every((sample) => sample.ok && sample.liveHeapPlusExternal > 0));
  const medians = usable
    ? {
        baseline: median(pairs.map((p) => p.baseline.liveHeapPlusExternal)),
        candidate: median(pairs.map((p) => p.candidate.liveHeapPlusExternal)),
        arrayBuffersBaseline: median(pairs.map((p) => p.baseline.liveArrayBuffers)),
        arrayBuffersCandidate: median(pairs.map((p) => p.candidate.liveArrayBuffers)),
      }
    : null;
  const saving = medians && medians.baseline > 0 ? 1 - medians.candidate / medians.baseline : null;
  return {
    rule: { metric: 'delta of heapUsed+external across index (3 gc before each read); ratio of median per-process deltas', minSaving: 0.25 },
    status: !usable ? 'invalid-sample' : saving >= 0.25 ? 'pass' : 'fail',
    pairs,
    medianLiveBytes: medians,
    saving,
    pass: saving !== null && saving >= 0.25,
  };
}

function timingCheck({ paths }, dir) {
  const attempts = [];
  for (let n = 1; n <= MAX_TIMING_ATTEMPTS; n++) {
    const result = runWorker(dir, {
      task: 'timing',
      baselinePath: paths.baseline,
      candidatePath: paths.candidate,
      lineCount: TIMING_LINES,
      blocks: TIMING_BLOCKS,
      minBatchMs: MIN_BATCH_MS,
    }, { timeoutMs: 900_000 });
    attempts.push(result);
    if (!result.ok || result.outputMismatches?.length) break; // error or output mismatch is final
    if (result.aaValid) break; // valid A/A: a FAIL is a real FAIL and stops here
  }
  const last = attempts.at(-1);
  const status = !last.ok ? 'error' : last.outputMismatches?.length ? 'output-mismatch' : !last.aaValid ? 'inconclusive' : last.pass ? 'pass' : 'fail';
  return {
    rule: {
      aaValid: 'abs relative median diff <= 10% and p95 diff <= 20% (relative to arm 1), up to 3 attempts',
      controls: 'candidate/baseline median <= 1.15 and p95 <= 1.25',
      repeatedTerms: 'candidate/baseline median <= 0.85',
      stats: 'nearest-rank median and p95 over per-operation ms of calibrated batches',
    },
    status,
    attempts,
    pass: status === 'pass',
  };
}

// ---------------------------------------------------------------- main

const args = parseArgs(process.argv.slice(2));
const wanted = args.mode === 'all' ? ['structure', 'memory', 'timing'] : [args.mode];
const checks = { structure: structureCheck, memory: memoryCheck, timing: timingCheck };
const privateDir = mkdtempSync(join(tmpdir(), 'p2-bench-'));
let report;
try {
  const results = {};
  for (const name of wanted) results[name] = checks[name](args, privateDir);
  report = {
    schema: 'p2-text-index-query-comparison/2',
    mode: args.mode,
    command: process.argv.slice(2),
    inputs: args.paths,
    environment: {
      node: process.version,
      v8: process.versions.v8,
      icu: process.versions.icu,
      unicode: process.versions.unicode,
      parentLocale: Intl.DateTimeFormat().resolvedOptions().locale,
      platform: `${process.platform}-${process.arch}`,
      childEnv: 'LC_ALL=C LANG=C TZ=UTC, private TEMP, same node binary',
    },
    method: {
      structure: `${STRUCTURE_LINES} lines through each real MCP stdio server (index_artifact), 3 gc, v8 heap snapshot, sentinel subtracted`,
      memory: `${MEMORY_PAIRS} fresh --expose-gc matched pairs, ${MEMORY_LINES} lines, ratio of median per-process deltas`,
      timing: `80-line file (few-line unique) and ${TIMING_LINES}-line file (other scenarios), ${TIMING_BLOCKS} warm ABBA blocks, batches >= ${MIN_BATCH_MS} ms, A/A first`,
    },
    results,
    pass: Object.values(results).every((r) => r.pass),
  };
  writeFileSync(args.paths.out, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' });
} catch (error) {
  console.error(`internal error: ${error?.message ?? error}`);
  process.exitCode = 2;
} finally {
  rmSync(privateDir, { recursive: true, force: true });
}
if (report) {
  console.log(`${report.pass ? 'PASS' : 'FAIL'} (${Object.entries(report.results).map(([k, v]) => `${k}:${v.pass ? 'pass' : 'fail'}`).join(' ')}) -> ${args.paths.out}`);
  process.exitCode = report.pass ? 0 : 1;
}
