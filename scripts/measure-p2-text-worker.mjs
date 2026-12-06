// Child-process worker for measure-p2-text-index-query.mjs. Not meant to be run by hand.
//
// Usage: node [--expose-gc] measure-p2-text-worker.mjs '<task json>'
// It prints exactly one JSON line: {"ok":true,...result} or {"ok":false,"error":"..."}.
//
// Tasks: structure | memory | timing
//
// Engine API (the only place that knows the call signatures):
//   baseline  module: await indexArtifact({path, allowedRoots:[dirname(path)]}) -> {artifactId, ...}
//                     queryArtifact({artifactId, query, maxTokens:512})
//                     summarizeArtifact({artifactId, maxTokens:512})
//   candidate module: sessionTextArtifacts.index / .query / .summarize take the same options
//                     and return index metadata including artifactId.
// Only the artifactId is held between calls; no text is ever passed in.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { performance } from 'node:perf_hooks';
import { pathToFileURL } from 'node:url';

const RECORD_KEYS = ['line', 'startByte', 'endByte', 'text', 'delimiter'];
const MARKER_KEY = 'p2CheckMarker';
const MAX_SNAPSHOT_BYTES = 480 * 1024 * 1024;
const MAX_BATCH_ITERATIONS = 1 << 20;
const SMALL_LINES = 80;
const MAX_TOKENS = 512;

// ---------------------------------------------------------------- fixture

const LEVELS = ['INFO', 'INFO', 'INFO', 'DEBUG', 'WARN'];
const PHRASES = [
  'connection accepted',
  'cache refreshed',
  'job scheduled',
  'payload validated',
  'session renewed',
  'metrics flushed',
  'config reloaded',
  'health check passed',
];
const EPOCH_MS = Date.UTC(2026, 2, 1);

/** Deterministic, ordinary ASCII log lines of roughly 80 bytes each. */
function plainLine(i) {
  const time = new Date(EPOCH_MS + i * 1000).toISOString();
  const request = i.toString(16).padStart(8, '0');
  return `${time} ${LEVELS[i % 5]} svc-${i % 23} req=${request} ${PHRASES[(i * 7) % 8]} user=u${(i * 31) % 997}`;
}

function buildLines(count) {
  return Array.from({ length: count }, (_, i) => plainLine(i));
}

/** Short ordinary file: the few-line unique marker appears on 3 lines. */
function buildSmallLines() {
  const lines = buildLines(SMALL_LINES);
  for (const i of [10, 40, 70]) lines[i] += ' token=zetarare77';
  return lines;
}

/** Large file: line-dense unique term plus the repeated-term markers. */
function buildLargeLines(count) {
  const lines = buildLines(count);
  for (let i = 2000; i < 2008; i++) lines[i] += ` ${'qdense91 '.repeat(24)}`.trimEnd();
  for (let i = 0; i < count; i += 97) lines[i] += ' retry';
  for (let i = 0; i < count; i += 89) lines[i] += ' backoff';
  return lines;
}

function writeCorpus(dir, name, lines) {
  const path = join(dir, name);
  const text = `${lines.join('\n')}\n`;
  writeFileSync(path, text, 'utf8');
  return { path, bytes: Buffer.byteLength(text) };
}

// ---------------------------------------------------------------- engines

async function importModule(modulePath) {
  const ns = await import(pathToFileURL(modulePath).href);
  const hasNamed = 'indexArtifact' in ns || 'sessionTextArtifacts' in ns;
  return !hasNamed && ns.default && typeof ns.default === 'object' ? ns.default : ns;
}

/** Engine methods take and return ids only: index(path) -> {artifactId, metadata}. */
async function loadEngine(role, modulePath) {
  const mod = await importModule(modulePath);
  let target;
  if (role === 'baseline') {
    for (const name of ['indexArtifact', 'queryArtifact', 'summarizeArtifact']) {
      if (typeof mod[name] !== 'function') throw new Error(`baseline module lacks ${name}`);
    }
    target = { index: mod.indexArtifact, query: mod.queryArtifact, summarize: mod.summarizeArtifact };
  } else {
    const session = mod.sessionTextArtifacts;
    for (const name of ['index', 'query', 'summarize']) {
      if (!session || typeof session[name] !== 'function') {
        throw new Error(`candidate module lacks sessionTextArtifacts.${name}`);
      }
    }
    target = {
      index: (o) => session.index(o),
      query: (o) => session.query(o),
      summarize: (o) => session.summarize(o),
    };
  }
  return {
    role,
    async index(path) {
      const record = await target.index({ path, allowedRoots: [dirname(path)] });
      const { artifactId, sha256, byteLength, lineCount } = record;
      assert.equal(typeof artifactId, 'string');
      const label = role === 'baseline' ? mod.artifactLabel(record) : record.label;
      return { artifactId, metadata: { artifactId, path: record.path, sha256, byteLength, lineCount, label } };
    },
    query: (artifactId, query) => target.query({ artifactId, query, maxTokens: MAX_TOKENS }),
    summarize: (artifactId) => target.summarize({ artifactId, maxTokens: MAX_TOKENS }),
  };
}

// ---------------------------------------------------------------- heap snapshot counting

/**
 * Counts object nodes that have all five RECORD_KEYS as own named (property) edges.
 * Extra edges (such as V8's __proto__) are allowed. Nodes that also carry the marker
 * edge are positive controls; exactly one is required and is subtracted from the count.
 */
function countRecordObjects(snapshotPath) {
  if (statSync(snapshotPath).size > MAX_SNAPSHOT_BYTES) throw new Error('heap snapshot too large to parse');
  const snap = JSON.parse(readFileSync(snapshotPath, 'utf8'));
  const { node_fields: nodeFields, node_types: nodeTypes, edge_fields: edgeFields, edge_types: edgeTypes } =
    snap.snapshot.meta;
  const nodeStride = nodeFields.length;
  const edgeStride = edgeFields.length;
  const [fType, fEdges] = ['type', 'edge_count'].map((n) => nodeFields.indexOf(n));
  const [eType, eName] = ['type', 'name_or_index'].map((n) => edgeFields.indexOf(n));
  const objectType = nodeTypes[0].indexOf('object');
  const propertyType = edgeTypes[0].indexOf('property');
  const { nodes, edges, strings } = snap;

  let matching = 0;
  let controls = 0;
  let edgeCursor = 0;
  for (let n = 0; n < nodes.length; n += nodeStride) {
    const first = edgeCursor;
    edgeCursor += nodes[n + fEdges] * edgeStride;
    if (nodes[n + fType] !== objectType) continue;
    const names = new Set();
    for (let e = first; e < edgeCursor; e += edgeStride) {
      if (edges[e + eType] === propertyType) names.add(strings[edges[e + eName]]);
    }
    if (RECORD_KEYS.every((k) => names.has(k))) {
      matching++;
      if (names.has(MARKER_KEY)) controls++;
    }
  }
  if (controls !== 1) throw new Error(`expected exactly one positive marked control, found ${controls}`);
  return { matching, controls, recordObjects: matching - controls };
}

// ---------------------------------------------------------------- structure (real MCP stdio server)

const PRELOAD_SOURCE = `const sentinel = { line: 1, startByte: 0, endByte: 2, text: 'ok', delimiter: '', ${MARKER_KEY}: true };
globalThis.__p2Sentinel = sentinel;
process.on('message', (m) => {
  if (!m || m.type !== 'p2-snapshot') return;
  try {
    for (let i = 0; i < 3; i++) globalThis.gc();
    require('node:v8').writeHeapSnapshot(m.file, { exposeNumericValues: true });
    if (globalThis.__p2Sentinel !== sentinel) throw new Error('sentinel lost');
    process.send({ type: 'p2-done' });
  } catch (e) { process.send({ type: 'p2-error', message: String(e && e.message) }); }
});
`;

/** Kills the child and resolves only after it has actually exited. */
async function stopChild(child) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  const exited = new Promise((resolve) => child.once('exit', resolve));
  child.kill();
  await exited;
}

async function structureTask({ role, serverPath, lineCount }) {
  const dir = mkdtempSync(join(tmpdir(), 'p2-stdio-'));
  const preload = join(dir, 'snapshot-preload.cjs');
  const snapshotFile = join(dir, 'server.heapsnapshot');
  let child;
  try {
    writeFileSync(preload, PRELOAD_SOURCE);
    const { path, bytes } = writeCorpus(dir, 'structure.log', buildLines(lineCount));
    child = spawn(
      process.execPath,
      ['--max-old-space-size=4096', '--expose-gc', '--require', preload, serverPath],
      {
        cwd: dir,
        env: { ...process.env, TCO_ALLOWED_ROOTS: dir },
        stdio: ['pipe', 'pipe', 'pipe', 'ipc'],
        windowsHide: true,
      },
    );
    child.stderr.resume();
    const pending = new Map();
    let buffered = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      buffered += chunk;
      let newline;
      while ((newline = buffered.indexOf('\n')) >= 0) {
        const line = buffered.slice(0, newline).trim();
        buffered = buffered.slice(newline + 1);
        if (!line) continue;
        let message;
        try { message = JSON.parse(line); } catch { continue; }
        pending.get(message.id)?.(message);
      }
    });
    const exited = new Promise((_, reject) => child.once('exit', () => reject(new Error('MCP server exited early'))));
    exited.catch(() => {});
    const deadline = (ms, what) => new Promise((_, reject) => setTimeout(() => reject(new Error(`timeout: ${what}`)), ms).unref());
    let nextId = 1;
    const request = (method, params) => {
      const id = nextId++;
      const reply = new Promise((resolve) => pending.set(id, resolve));
      child.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', id, method, params })}\n`);
      return Promise.race([reply, exited, deadline(60_000, method)]);
    };

    await request('initialize', {
      protocolVersion: '2025-03-26',
      capabilities: {},
      clientInfo: { name: 'p2-structure-check', version: '1' },
    });
    child.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' })}\n`);
    const reply = await request('tools/call', { name: 'index_artifact', arguments: { path } });
    if (reply.error || reply.result?.isError) throw new Error('MCP index_artifact returned an error');
    assert.strictEqual(reply.result.structuredContent.lineCount, lineCount);

    const done = new Promise((resolve) => child.once('message', resolve));
    child.send({ type: 'p2-snapshot', file: snapshotFile });
    const ack = await Promise.race([done, exited, deadline(180_000, 'snapshot')]);
    if (ack?.type !== 'p2-done') throw new Error(`server snapshot failed: ${ack?.message ?? 'unknown'}`);
    return { role, via: 'stdio-server', lineCount, bytes, ...countRecordObjects(snapshotFile) };
  } finally {
    if (child) await stopChild(child);
    rmSync(dir, { recursive: true, force: true });
  }
}

// ---------------------------------------------------------------- memory

function settledMemory() {
  if (typeof globalThis.gc !== 'function') throw new Error('--expose-gc is required');
  for (let i = 0; i < 3; i++) globalThis.gc();
  const { heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { heapUsed, external, arrayBuffers };
}

// Generate the file in a separate process so fixture strings never enter the measured heap.
function memoryFixtureTask({ dir, lineCount }) {
  return writeCorpus(dir, 'memory.log', buildLines(lineCount));
}

async function memoryTask({ role, modulePath, path, bytes, lineCount }) {
  const engine = await loadEngine(role, modulePath);
  const before = settledMemory();
  const { artifactId } = await engine.index(path);
  const after = settledMemory();
  return {
    role, lineCount, bytes, artifactIdHeld: Boolean(artifactId), before, after,
    liveHeapPlusExternal: after.heapUsed + after.external - (before.heapUsed + before.external),
    liveArrayBuffers: after.arrayBuffers - before.arrayBuffers,
  };
}

// ---------------------------------------------------------------- timing

const sorted = (xs) => [...xs].sort((a, b) => a - b);
const nearestRank = (xs, p) => sorted(xs)[Math.max(0, Math.ceil((p / 100) * xs.length) - 1)];
const summarizeSamples = (samples) => ({ median: nearestRank(samples, 50), p95: nearestRank(samples, 95), samples });

let sink = 0;
function consume(result) {
  if (typeof result === 'string' || Array.isArray(result)) return result.length;
  return result && typeof result === 'object' ? Object.keys(result).length : 1;
}

async function runBatch(arm, iterations) {
  const start = performance.now();
  for (let i = 0; i < iterations; i++) sink += consume(await arm.run());
  return (performance.now() - start) / iterations; // ms per operation
}

/** Doubles the batch size until one batch takes at least minBatchMs. */
async function calibrate(arm, minBatchMs) {
  let n = 1;
  for (;;) {
    const start = performance.now();
    for (let i = 0; i < n; i++) sink += consume(await arm.run());
    if (performance.now() - start >= minBatchMs || n >= MAX_BATCH_ITERATIONS) return n;
    n *= 2;
  }
}

/** Alternates arm order each pass so no arm is always warmed first. */
async function warm(arms, minBatchMs) {
  for (let pass = 0; pass < 4; pass++) {
    const order = pass % 2 === 0 ? arms : [...arms].reverse();
    for (const arm of order) arm.batch = await calibrate(arm, minBatchMs);
  }
}

/** ABBA / BAAB blocks, alternating, so each arm gets two samples per block in balanced positions. */
async function runBlocks(armA, armB, blocks) {
  for (let b = 0; b < blocks; b++) {
    const order = b % 2 === 0 ? [armA, armB, armB, armA] : [armB, armA, armA, armB];
    for (const arm of order) arm.samples.push(await runBatch(arm, arm.batch));
  }
}

async function comparePair(labelA, runA, labelB, runB, { blocks, minBatchMs }) {
  const armA = { label: labelA, run: runA, samples: [] };
  const armB = { label: labelB, run: runB, samples: [] };
  await warm([armA, armB], minBatchMs);
  // Use the same warmed batch size on both sides. A margin covers subsequent JIT warm-up.
  armA.batch = armB.batch = 2 * Math.max(armA.batch, armB.batch);
  await runBlocks(armA, armB, blocks);
  const describe = (a) => ({ label: a.label, batchIterations: a.batch, ...summarizeSamples(a.samples) });
  return { a: describe(armA), b: describe(armB) };
}

const relDiff = (a, b) => Math.abs(b - a) / a;

function scenarioList() {
  const alternating = Array.from({ length: 16 }, (_, i) => (i % 2 === 0 ? 'retry' : 'backoff'));
  return [
    { id: 'few-line-unique', kind: 'control', file: 'small', query: 'zetarare77' },
    { id: 'line-dense-unique', kind: 'control', file: 'large', query: 'qdense91' },
    { id: 'repeated-terms-16-of-2', kind: 'speedup', file: 'large', query: alternating.join(' ') },
    { id: 'dense-positive-hits', kind: 'control', file: 'large', query: 'INFO' },
  ];
}

async function timingTask({ baselinePath, candidatePath, lineCount, blocks, minBatchMs }) {
  const dir = mkdtempSync(join(tmpdir(), 'p2-timing-'));
  try {
    const files = {
      small: writeCorpus(dir, 'small.log', buildSmallLines()),
      large: writeCorpus(dir, 'large.log', buildLargeLines(lineCount)),
    };
    const baseline = await loadEngine('baseline', baselinePath);
    const candidate = await loadEngine('candidate', candidatePath);

    // Hold only ids per file; metadata (everything but artifactId) is compared once and dropped.
    const ids = { small: {}, large: {} };
    const outputMismatches = [];
    for (const name of Object.keys(files)) {
      const b = await baseline.index(files[name].path);
      const c = await candidate.index(files[name].path);
      ids[name] = { baseline: b.artifactId, candidate: c.artifactId };
      try {
        assert.deepStrictEqual(c.metadata, b.metadata);
      } catch {
        outputMismatches.push(`metadata:${name}`);
      }
      try {
        assert.deepStrictEqual(await candidate.summarize(c.artifactId), await baseline.summarize(b.artifactId));
      } catch {
        outputMismatches.push(`summary:${name}`);
      }
    }

    const scenarios = scenarioList();
    // Public query output must be identical; checked once, outside any timing.
    for (const s of scenarios) {
      const id = ids[s.file];
      try {
        assert.deepStrictEqual(await candidate.query(id.candidate, s.query), await baseline.query(id.baseline, s.query));
      } catch {
        outputMismatches.push(`query:${s.id}`);
      }
    }

    const fixture = {
      locale: Intl.DateTimeFormat().resolvedOptions().locale,
      files: Object.fromEntries(Object.entries(files).map(([k, f]) => [k, { bytes: f.bytes, lines: k === 'small' ? SMALL_LINES : lineCount }])),
      blocks,
      minBatchMs,
      scenarios: scenarios.map((s) => {
        const terms = s.query.split(/\s+/);
        return { id: s.id, kind: s.kind, file: s.file, query: s.query, termCount: terms.length, distinctTerms: new Set(terms).size };
      }),
    };
    if (outputMismatches.length > 0) return { fixture, outputMismatches, pass: false, aaValid: null };

    const options = { blocks, minBatchMs };
    const results = [];
    for (const s of scenarios) {
      const id = ids[s.file];
      const run = (engine, artifactId) => () => engine.query(artifactId, s.query);
      // A/A first: same engine against itself. Comparison only runs when both A/A runs are valid.
      const aa = [];
      for (const [label, engine, artifactId] of [['baseline', baseline, id.baseline], ['candidate', candidate, id.candidate]]) {
        const r = await comparePair(`${label}-1`, run(engine, artifactId), `${label}-2`, run(engine, artifactId), options);
        const medianDiff = relDiff(r.a.median, r.b.median);
        const p95Diff = relDiff(r.a.p95, r.b.p95);
        aa.push({ engine: label, a: r.a, b: r.b, medianDiff, p95Diff, valid: medianDiff <= 0.1 && p95Diff <= 0.2 });
      }
      const aaValid = aa.every((d) => d.valid);
      results.push({ scenario: s.id, aa, aaValid });
    }
    const aaValid = results.every((r) => r.aaValid);
    if (aaValid) {
      for (const [index, s] of scenarios.entries()) {
        const id = ids[s.file];
        const comparison = await comparePair(
          'baseline', () => baseline.query(id.baseline, s.query),
          'candidate', () => candidate.query(id.candidate, s.query), options,
        );
        const medianRatio = comparison.b.median / comparison.a.median;
        const p95Ratio = comparison.b.p95 / comparison.a.p95;
        const ok = s.kind === 'speedup' ? medianRatio <= 0.85 : medianRatio <= 1.15 && p95Ratio <= 1.25;
        Object.assign(results[index], { comparison, rule: { kind: s.kind, medianRatio, p95Ratio, ok } });
      }
    }
    return {
      fixture,
      outputMismatches,
      results,
      aaValid,
      pass: aaValid && results.every((r) => r.rule.ok),
      sink,
    };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

// ---------------------------------------------------------------- main

const TASKS = {
  structure: structureTask,
  'memory-fixture': memoryFixtureTask,
  memory: memoryTask,
  timing: timingTask,
};

let output;
try {
  const task = JSON.parse(process.argv[2]);
  const handler = TASKS[task.task];
  if (!handler) throw new Error(`unknown task ${task.task}`);
  output = { ok: true, locale: Intl.DateTimeFormat().resolvedOptions().locale, ...(await handler(task)) };
} catch (error) {
  output = { ok: false, error: String(error?.message ?? error).slice(0, 500) };
}
process.stdout.write(`${JSON.stringify(output)}\n`);
