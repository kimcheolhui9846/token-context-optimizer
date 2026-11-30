// B7 advanced readers (Tier E): one dispatch per frozen call, per model arm. No retry, no resume.
import { createHash } from 'node:crypto';
import { lstat, mkdir, open, readFile, realpath, rmdir } from 'node:fs/promises';
import { dirname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { loadEnv } from '../src/env.mjs';
import { buildBody, planCalls } from './b7-hosted.mjs';

export const MODELS = Object.freeze({
  'claude-opus-5-5': Object.freeze({ inputNano: 4000, outputNano: 20000, capNano: 600000000 }),
  'claude-fable-5-2': Object.freeze({ inputNano: 8000, outputNano: 40000, capNano: 1200000000 }),
});
export const PINS = Object.freeze({
  manifestSha256: 'ef268d8118adacd20439a6f5515a26b2b1ededa97b9cc9ba1876540188297582',
  ledgerSha256: 'd9108b52c92ecf438df33909151bca495a12207fb0f01df9ca3e3cb2c3527011',
  viewsSha256: 'a72d141463524ead0ba4f729d892233a2d6c5c6ace7782525df3dfddf3e7173e',
  hostedSha256: 'eae52fbd2cd3c7da2456b7e47822a68631a4ecd957767cf1c9343643ae5f1b56',
});

const URL_MESSAGES = 'https://api.anthropic.com/v1/messages';
const MAX_TOKENS = 256;
const MAX_COUNT = 100000;
const MAX_USAGE = 10000000;
const MAX_TEXT = 20000;
const TIMEOUT_MS = 90000;
const LOCK = 'b7-advanced.lock';
const JOURNAL = 'journal.jsonl';

const sha = value => createHash('sha256').update(value).digest('hex');
const canonical = text => text.replaceAll('\r\n', '\n');
const isHex = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const hasExactKeys = (value, keys) => isObject(value) && Object.keys(value).sort().join() === [...keys].sort().join();
const isInside = (parent, child) => {
  const rel = relative(parent, child);
  return !isAbsolute(rel) && rel !== '..' && !rel.startsWith('../') && !rel.startsWith('..' + String.fromCharCode(92));
};
function check(ok, message) { if (!ok) throw new Error(message); }

async function verifiedImage(root, view) {
  check(isObject(view) && isHex(view.sha256) && typeof view.file === 'string', 'invalid view');
  check(Number.isInteger(view.width) && view.width > 0 && view.width <= 960 &&
    Number.isInteger(view.height) && view.height > 0 && view.height <= 880, 'invalid image dimensions');
  const expected = resolve(root, view.file);
  check(expected !== root && isInside(root, expected), 'unexpected image path');
  // A symlink or junction anywhere below the root changes the real path.
  check(!(await lstat(expected)).isSymbolicLink() && (await realpath(expected)) === expected, 'unexpected image path');
  const bytes = await readFile(expected);
  check(sha(bytes) === view.sha256, 'image hash mismatch');
  return bytes;
}

export function reservationFor(model, inputCount) {
  check(Object.hasOwn(MODELS, model), 'unknown model');
  check(Number.isSafeInteger(inputCount) && inputCount > 0 && inputCount <= MAX_COUNT, 'invalid input count');
  const reserveInput = Math.floor((112 * inputCount + 99) / 100) + 64;
  const price = MODELS[model];
  return { reserveInput, reserveNanoUSD: reserveInput * price.inputNano + MAX_TOKENS * price.outputNano };
}

export function buildRequest(model, question, mime, bytes) {
  check(Object.hasOwn(MODELS, model), 'unknown model');
  const { system, messages } = buildBody('anthropic', question, mime, bytes);
  return { model, system, messages, output_config: { effort: 'low' }, max_tokens: MAX_TOKENS, service_tier: 'standard_only' };
}

export async function preflight(args, pins = PINS) {
  const model = args.model;
  check(Object.hasOwn(MODELS, model), 'unknown model');
  for (const name of ['base', 'images', 'counts']) check(typeof args[name] === 'string' && args[name], 'missing --' + name);

  const source = await readFile(fileURLToPath(new URL('./b7-hosted.mjs', import.meta.url)), 'utf8');
  check(sha(canonical(source)) === pins.hostedSha256, 'frozen source hash mismatch');
  const text = async name => canonical(await readFile(join(args.base, name), 'utf8'));
  const manifest = await text('manifest.json');
  const ledger = await text('ledger-gold.json');
  const views = await text('views.jsonl');
  const freeze = JSON.parse(await text('freeze.json'));
  check(sha(manifest) === pins.manifestSha256, 'manifest hash mismatch');
  check(sha(ledger) === pins.ledgerSha256, 'ledger hash mismatch');
  check(sha(views) === pins.viewsSha256, 'views hash mismatch');
  check(Object.keys(PINS).every(name => freeze[name] === pins[name]) && freeze.plannedCalls === 144 &&
    freeze.perModelCalls === 72 && freeze.broadRequeries === 24, 'freeze record differs from pins');

  const rows = views.trimEnd().split('\n').map(line => JSON.parse(line));
  check(rows.length === 48 && new Set(rows.map(row => row.id)).size === 48 &&
    new Set(rows.map(row => row.pageId)).size === 24 &&
    rows.every(row => typeof row.id === 'string' && /^[A-Za-z0-9_-]{1,40}$/.test(row.id)), 'invalid roster');
  const calls = planCalls(rows, 'anthropic');
  check(calls.length === 72 && calls.filter(call => call.stage === 'retry').length === 24, 'invalid roster size');

  const root = await realpath(args.images);
  for (const row of rows) {
    await verifiedImage(root, row.first);
    await verifiedImage(root, row.original);
  }

  const counted = JSON.parse(await readFile(args.counts, 'utf8'));
  check(hasExactKeys(counted, ['model', 'counts']) && counted.model === model &&
    Array.isArray(counted.counts) && counted.counts.length === calls.length, 'invalid counts file');
  const roster = calls.map((call, index) => {
    const count = counted.counts[index];
    check(hasExactKeys(count, ['id', 'stage', 'imageSha256', 'inputTokens']) && count.id === call.id &&
      count.stage === call.stage && count.imageSha256 === call.imageSha256, 'counts do not match roster order');
    return { id: call.id, stage: call.stage, imageSha256: call.imageSha256, question: call.question, view: call.view,
      inputCount: count.inputTokens, ...reservationFor(model, count.inputTokens) };
  });
  for (const call of roster) buildRequest(model, call.question, call.view.mime, Buffer.alloc(0));

  const sum = field => roster.reduce((total, call) => total + call[field], 0);
  const totals = { model, calls: roster.length, countedInputTokens: sum('inputCount'), reservedInputTokens: sum('reserveInput'),
    reserveNanoUSD: sum('reserveNanoUSD'), capNanoUSD: MODELS[model].capNano };
  check(totals.reserveNanoUSD <= totals.capNanoUSD, 'arm cap exceeded');
  return { model, root, roster, totals };
}

function readUsage(u) {
  if (!isObject(u)) return null;
  const usage = { inputTokens: u.input_tokens, outputTokens: u.output_tokens,
    cacheReadTokens: u.cache_read_input_tokens ?? 0, cacheCreationTokens: u.cache_creation_input_tokens ?? 0 };
  const valid = Object.values(usage).every(n => Number.isSafeInteger(n) && n >= 0 && n <= MAX_USAGE);
  return valid && usage.inputTokens > 0 ? usage : null;
}

function evaluate(model, json, reservation) {
  const usage = readUsage(json?.usage);
  const fail = code => ({ ok: false, code, ...(usage ? { reportedUsage: usage } : {}) });
  if (!isObject(json) || json.type !== 'message' || json.role !== 'assistant') return fail('invalid_response');
  if (json.model !== model) return fail('model_mismatch');
  if (!usage) return fail('invalid_usage');
  if (usage.cacheReadTokens !== 0 || usage.cacheCreationTokens !== 0) return fail('cache_anomaly');
  if (json.usage.service_tier != null && json.usage.service_tier !== 'standard') return fail('service_tier_mismatch');
  if (usage.inputTokens > reservation.reserveInput || usage.outputTokens > MAX_TOKENS) return fail('usage_exceeds_reservation');
  const costNanoUSD = usage.inputTokens * MODELS[model].inputNano + usage.outputTokens * MODELS[model].outputNano;
  if (costNanoUSD > reservation.reserveNanoUSD) return fail('usage_exceeds_reservation');
  if (!['end_turn', 'max_tokens', 'refusal'].includes(json.stop_reason)) return fail('unexpected_stop_reason');
  if (!Array.isArray(json.content)) return fail('unexpected_content');
  let text = '';
  for (const block of json.content) {
    if (block?.type === 'text' && typeof block.text === 'string') text += block.text;
    else if (block?.type !== 'thinking' && block?.type !== 'redacted_thinking') return fail('unexpected_content');
  }
  if (text.length > MAX_TEXT) return fail('unexpected_content');
  return { ok: true, result: { text, stopReason: json.stop_reason, usage, returnedModel: json.model, costNanoUSD } };
}

// Exactly one HTTP attempt. Provider problems are returned as sanitized codes, never thrown.
export async function dispatchOne({ model, body, reservation, secret, transport }) {
  let response;
  try {
    response = await transport(URL_MESSAGES, {
      method: 'POST',
      headers: { 'x-api-key': secret, 'anthropic-version': '2023-06-01', 'content-type': 'application/json' },
      redirect: 'manual',
      signal: AbortSignal.timeout(TIMEOUT_MS),
      body,
    });
  } catch {
    return { ok: false, code: 'network_or_timeout' };
  }
  if (response.status !== 200) {
    const failure = { ok: false, code: 'http_error' };
    if (Number.isInteger(response.status)) failure.httpStatus = response.status;
    try {
      const json = await response.json();
      const type = json?.error?.type;
      if (typeof type === 'string' && /^[a-z_]{1,60}$/.test(type)) failure.errorType = type;
      const usage = readUsage(json?.usage);
      if (usage) failure.reportedUsage = usage;
    } catch {
      // The status alone is enough; raw error bodies are never retained.
    }
    return failure;
  }
  try {
    return evaluate(model, await response.json(), reservation);
  } catch {
    return { ok: false, code: 'unparseable_response' };
  }
}

async function append(log, record) {
  await log.appendFile(JSON.stringify(record) + '\n');
  await log.sync();
}

async function stateFolder(path) {
  check(typeof path === 'string' && path, 'missing --state');
  check((await lstat(path)).isDirectory(), 'state must be an existing real directory');
  const folder = await realpath(path);
  const repository = await realpath(resolve(dirname(fileURLToPath(import.meta.url)), '..', '..'));
  check(!isInside(repository, folder), 'state must be outside the repository');
  return folder;
}

export async function execute(args, { transport = fetch, credentials = loadEnv, pins = PINS } = {}) {
  const { model, root, roster, totals } = await preflight(args, pins);
  if (args.paid !== true) return { ok: true, mode: 'dry', ...totals };

  const folder = await stateFolder(args.state);
  const secret = (await credentials())?.anthropicKey;
  check(typeof secret === 'string' && secret, 'provider credential missing');
  const lock = join(folder, LOCK);
  try {
    await mkdir(lock);
  } catch (error) {
    if (error.code === 'EEXIST') throw new Error('arm lock exists; manual reconciliation required');
    throw error;
  }

  let log;
  let unresolved = false;
  let reserved = 0;
  let cost = 0;
  let truncated = 0;
  let blank = 0;
  try {
    try {
      log = await open(join(folder, JOURNAL), 'wx');
    } catch (error) {
      if (error.code === 'EEXIST') throw new Error('prior journal exists; no resume or redispatch');
      throw error;
    }
    for (const call of roster) {
      const bytes = await verifiedImage(root, call.view);
      const body = JSON.stringify(buildRequest(model, call.question, call.view.mime, bytes));
      const identity = { model, id: call.id, stage: call.stage, imageSha256: call.imageSha256 };
      const extra = { payloadSha256: sha(body), freezeViewsSha256: pins.viewsSha256 };
      check(reserved + call.reserveNanoUSD <= MODELS[model].capNano, 'arm cap exceeded');
      unresolved = true;
      await append(log, { event: 'reserved', ...identity, inputCount: call.inputCount, reserveInput: call.reserveInput,
        maxTokens: MAX_TOKENS, reserveNanoUSD: call.reserveNanoUSD, ...extra });
      reserved += call.reserveNanoUSD;
      const outcome = await dispatchOne({ model, body, reservation: call, secret, transport });
      if (!outcome.ok) {
        const { ok, ...failure } = outcome;
        await append(log, { event: 'fatal', ...identity, ...failure, billing: 'unknown',
          upperBoundNanoUSD: call.reserveNanoUSD, ...extra });
        unresolved = false;
        throw new Error('arm stopped: ' + outcome.code + '; no retry');
      }
      await append(log, { event: 'response', ...identity, ...outcome.result, ...extra });
      unresolved = false;
      cost += outcome.result.costNanoUSD;
      if (outcome.result.stopReason === 'max_tokens') truncated += 1;
      if (!outcome.result.text.trim()) blank += 1;
    }
  } finally {
    await log?.close();
    // An unrecorded outcome keeps the lock. A written journal always blocks a rerun.
    if (!unresolved) await rmdir(lock);
  }
  return { ok: true, mode: 'paid', model, responses: roster.length, reservedNanoUSD: reserved, costNanoUSD: cost,
    maxTokensStops: truncated, blankResponses: blank };
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  try {
    const options = Object.fromEntries(['model', 'base', 'images', 'counts', 'state'].map(name => [name, { type: 'string' }]));
    const { values } = parseArgs({ options: { ...options, paid: { type: 'boolean' } } });
    console.log(JSON.stringify(await execute(values)));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
