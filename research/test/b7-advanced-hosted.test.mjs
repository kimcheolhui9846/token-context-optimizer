// Offline fixtures only: synthetic roster, fake transport, fake credential.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readdir, readFile, realpath, rename, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { execute, PINS, preflight, reservationFor } from '../tools/b7-advanced-hosted.mjs';

const OPUS = 'claude-opus-5-5';
const FABLE = 'claude-fable-5-2';
const KEY = 'FAKE-KEY-NEVER-LOGGED';
const sha = value => createHash('sha256').update(value).digest('hex');

async function fixture(t, { mutateRows } = {}) {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'b7adv-')));
  t.after(() => rm(root, { recursive: true, force: true }));
  const base = join(root, 'base');
  const images = join(root, 'prepared');
  await mkdir(base);
  await mkdir(join(images, 'images'), { recursive: true });
  const view = async (name, kind) => {
    const bytes = Buffer.from('synthetic ' + name);
    await writeFile(join(images, 'images', name + '.png'), bytes);
    return { kind, file: 'images/' + name + '.png', mime: 'image/png', width: 100, height: 100, sha256: sha(bytes) };
  };
  const rows = [];
  for (let page = 1; page <= 24; page += 1) {
    const original = await view('page' + page, 'original');
    for (const broad of [true, false]) {
      const id = 'q' + String(rows.length + 1).padStart(3, '0');
      rows.push({ id, pageId: 'p' + page, retry: broad,
        question: broad ? 'What is the total number of units?' : 'How many units are listed for CEDAR?',
        first: await view(id, 'crop'), original });
    }
  }
  mutateRows?.(rows);
  const manifest = '{}\n';
  const ledger = '[]\n';
  const views = rows.map(row => JSON.stringify(row)).join('\n') + '\n';
  const pins = { manifestSha256: sha(manifest), ledgerSha256: sha(ledger), viewsSha256: sha(views), hostedSha256: PINS.hostedSha256 };
  await writeFile(join(base, 'manifest.json'), manifest);
  await writeFile(join(base, 'ledger-gold.json'), ledger);
  await writeFile(join(base, 'views.jsonl'), views);
  await writeFile(join(base, 'freeze.json'), JSON.stringify({ ...pins, plannedCalls: 144, perModelCalls: 72, broadRequeries: 24 }));
  const counts = rows.flatMap(row => (row.retry ? ['first', 'retry'] : ['first']).map(stage => ({
    id: row.id, stage, imageSha256: (stage === 'retry' ? row.original : row.first).sha256, inputTokens: 500 })));
  const countsFile = async (model, list = counts, name = 'counts.json') => {
    const path = join(root, name);
    await writeFile(path, JSON.stringify({ model, counts: list }));
    return path;
  };
  const state = async name => {
    const path = join(root, name);
    await mkdir(path);
    return path;
  };
  const args = { model: OPUS, base, images, counts: await countsFile(OPUS), state: await state('state'), paid: true };
  return { root, args, pins, counts, countsFile, state };
}

const message = (overrides = {}) => ({
  type: 'message', role: 'assistant', model: OPUS, stop_reason: 'end_turn',
  content: [{ type: 'thinking', thinking: 'PRIVATE-THOUGHT', signature: 'x' }, { type: 'text', text: '42' }],
  usage: { input_tokens: 500, output_tokens: 10, cache_read_input_tokens: 0, cache_creation_input_tokens: 0, service_tier: 'standard' },
  ...overrides,
});
const reply = (json, status = 200) => ({ status, json: async () => json });
const credentials = () => ({ anthropicKey: KEY });
const journal = async state => (await readFile(join(state, 'journal.jsonl'), 'utf8')).trimEnd().split('\n').map(line => JSON.parse(line));
const forbidden = () => { throw new Error('must not be called'); };

test('reservation arithmetic uses integer ceiling and rejects unsafe counts', () => {
  assert.deepEqual(reservationFor(OPUS, 500), { reserveInput: 624, reserveNanoUSD: 7616000 });
  assert.equal(reservationFor(OPUS, 501).reserveInput, 626);
  for (const bad of [0, -1, 1.5, '500', Number.MAX_SAFE_INTEGER, Infinity]) {
    assert.throws(() => reservationFor(OPUS, bad), /invalid input count/);
  }
  assert.throws(() => reservationFor('other-model', 500), /unknown model/);
});

test('dry mode reports totals for both arms without auth, transport or journal', async t => {
  const f = await fixture(t);
  const options = { pins: f.pins, transport: forbidden, credentials: forbidden };
  const opus = await execute({ ...f.args, paid: false }, options);
  assert.equal(opus.calls, 72);
  assert.equal(opus.reservedInputTokens, 44928);
  assert.equal(opus.reserveNanoUSD, 548352000);
  const fable = await execute({ ...f.args, model: FABLE, counts: await f.countsFile(FABLE, f.counts, 'fable.json'), paid: false }, options);
  assert.equal(fable.reserveNanoUSD, 1096704000);
  assert.deepEqual(await readdir(f.args.state), []);
});

test('default pins reject a synthetic dataset', async t => {
  const f = await fixture(t);
  await assert.rejects(preflight(f.args), /manifest hash mismatch/);
});

test('preflight rejects altered counts, caps and unknown models', async t => {
  const f = await fixture(t);
  const change = (index, patch) => f.counts.map((count, i) => (i === index ? { ...count, ...patch } : count));
  const cases = [
    [[f.counts[1], f.counts[0], ...f.counts.slice(2)], /roster order/],
    [[f.counts[0], f.counts[0], ...f.counts.slice(2)], /roster order/],
    [f.counts.slice(1), /invalid counts file/],
    [change(3, { extra: 1 }), /roster order/],
    [change(3, { inputTokens: Number.MAX_SAFE_INTEGER }), /invalid input count/],
    [change(3, { inputTokens: 0 }), /invalid input count/],
    [f.counts.map(count => ({ ...count, inputTokens: 2000 })), /arm cap exceeded/],
  ];
  for (const [list, expected] of cases) {
    await assert.rejects(preflight({ ...f.args, counts: await f.countsFile(OPUS, list, 'bad.json') }, f.pins), expected);
  }
  await assert.rejects(preflight({ ...f.args, model: FABLE }, f.pins), /invalid counts file/);
  await assert.rejects(preflight({ ...f.args, model: 'other-model' }, f.pins), /unknown model/);
});

test('preflight rejects tampered images, duplicate ids, path escapes and linked folders', async t => {
  const tampered = await fixture(t);
  await writeFile(join(tampered.args.images, 'images', 'page24.png'), 'changed');
  await assert.rejects(preflight(tampered.args, tampered.pins), /image hash mismatch/);

  const duplicate = await fixture(t, { mutateRows: rows => { rows[1].id = rows[0].id; } });
  await assert.rejects(preflight(duplicate.args, duplicate.pins), /invalid roster/);

  const escape = await fixture(t, { mutateRows: rows => { rows[0].first.file = '../outside.png'; } });
  await assert.rejects(preflight(escape.args, escape.pins), /unexpected image path/);

  const linked = await fixture(t);
  const real = join(linked.root, 'elsewhere');
  await rename(join(linked.args.images, 'images'), real);
  await symlink(real, join(linked.args.images, 'images'), 'junction');
  await assert.rejects(preflight(linked.args, linked.pins), /unexpected image path/);
});

test('paid run reserves durably, keeps only visible text and refuses a rerun', async t => {
  const f = await fixture(t);
  let calls = 0;
  const transport = async (url, init) => {
    calls += 1;
    assert.equal(url, 'https://api.anthropic.com/v1/messages');
    assert.equal(init.method, 'POST');
    assert.equal(init.redirect, 'manual');
    assert.ok(init.signal instanceof AbortSignal);
    assert.equal(init.headers['anthropic-version'], '2023-06-01');
    assert.equal(init.headers['x-api-key'], KEY);
    const body = JSON.parse(init.body);
    assert.deepEqual(Object.keys(body).sort(), ['max_tokens', 'messages', 'model', 'output_config', 'service_tier', 'system']);
    assert.equal(body.max_tokens, 256);
    assert.deepEqual(body.output_config, { effort: 'low' });
    assert.equal(body.service_tier, 'standard_only');
    assert.deepEqual(body.messages[0].content.map(block => block.type), ['image', 'text']);
    const events = await journal(f.args.state);
    assert.equal(events.length, calls * 2 - 1);
    assert.equal(events.at(-1).event, 'reserved');
    assert.equal(events.at(-1).payloadSha256, sha(init.body));
    if (calls === 1) {
      return reply(message({ stop_reason: 'max_tokens', content: [{ type: 'thinking', thinking: 'PRIVATE-THOUGHT' }],
        usage: { input_tokens: 500, output_tokens: 256 } }));
    }
    return reply(message());
  };
  const options = { pins: f.pins, transport, credentials };
  const summary = await execute(f.args, options);
  assert.equal(calls, 72);
  assert.equal(summary.costNanoUSD, 163320000);
  assert.equal(summary.maxTokensStops, 1);
  assert.equal(summary.blankResponses, 1);
  const events = await journal(f.args.state);
  assert.equal(events.length, 144);
  assert.equal(events[0].maxTokens, 256);
  assert.equal(events[0].inputCount, 500);
  assert.equal(events[0].reserveInput, 624);
  assert.equal(events[1].text, '');
  assert.equal(events[1].stopReason, 'max_tokens');
  assert.deepEqual(events[1].usage, { inputTokens: 500, outputTokens: 256, cacheReadTokens: 0, cacheCreationTokens: 0 });
  assert.equal(events[3].text, '42');
  const raw = await readFile(join(f.args.state, 'journal.jsonl'), 'utf8');
  assert.ok(!raw.includes('PRIVATE-THOUGHT') && !raw.includes(KEY));
  assert.deepEqual(await readdir(f.args.state), ['journal.jsonl']);
  await assert.rejects(execute(f.args, options), /prior journal exists/);
  assert.equal(calls, 72);
  assert.deepEqual(await readdir(f.args.state), ['journal.jsonl']);
});

test('refusal with no visible output is recorded as a valid response', async t => {
  const f = await fixture(t);
  await execute(f.args, { pins: f.pins, credentials, transport: async () => reply(message({ stop_reason: 'refusal', content: [] })) });
  const events = await journal(f.args.state);
  assert.equal(events[1].event, 'response');
  assert.equal(events[1].stopReason, 'refusal');
  assert.equal(events[1].text, '');
});

test('every failure stops the whole arm after one dispatch with a sanitized terminal record', async t => {
  const f = await fixture(t);
  const usage = patch => message({ usage: { input_tokens: 500, output_tokens: 10, ...patch } });
  const cases = [
    ['http_error', async () => reply({ error: { type: 'rate_limit_error', message: 'PRIVATE-DETAIL' } }, 429)],
    ['http_error', async () => reply({ error: { type: 'invalid_request_error', message: 'PRIVATE-DETAIL' } }, 400)],
    ['http_error', async () => reply(null, 307)],
    ['network_or_timeout', async () => { throw new Error('PRIVATE-DETAIL'); }],
    ['unparseable_response', async () => ({ status: 200, json: async () => { throw new Error('PRIVATE-DETAIL'); } })],
    ['invalid_response', async () => reply(null)],
    ['model_mismatch', async () => reply(message({ model: FABLE }))],
    ['invalid_usage', async () => reply(message({ usage: undefined }))],
    ['invalid_usage', async () => reply(usage({ output_tokens: -1 }))],
    ['invalid_usage', async () => reply(usage({ input_tokens: Number.MAX_SAFE_INTEGER }))],
    ['cache_anomaly', async () => reply(usage({ cache_read_input_tokens: 1 }))],
    ['cache_anomaly', async () => reply(usage({ cache_creation_input_tokens: 1 }))],
    ['service_tier_mismatch', async () => reply(usage({ service_tier: 'priority' }))],
    ['usage_exceeds_reservation', async () => reply(usage({ input_tokens: 625 }))],
    ['usage_exceeds_reservation', async () => reply(usage({ output_tokens: 257 }))],
    ['unexpected_stop_reason', async () => reply(message({ stop_reason: 'tool_use' }))],
    ['unexpected_content', async () => reply(message({ content: [{ type: 'tool_use', name: 'x' }] }))],
  ];
  for (const [index, [code, respond]] of cases.entries()) {
    const state = await f.state('failure' + index);
    let calls = 0;
    const options = { pins: f.pins, credentials, transport: async () => { calls += 1; return respond(); } };
    await assert.rejects(execute({ ...f.args, state }, options), new RegExp(code));
    const events = await journal(state);
    assert.deepEqual(events.map(event => event.event), ['reserved', 'fatal'], code);
    assert.equal(events[1].code, code);
    assert.equal(events[1].billing, 'unknown');
    assert.equal(events[1].upperBoundNanoUSD, 7616000);
    assert.ok(!JSON.stringify(events).includes('PRIVATE'), code);
    await assert.rejects(execute({ ...f.args, state }, options), /prior journal exists/);
    assert.equal(calls, 1, code);
    assert.deepEqual(await readdir(state), ['journal.jsonl']);
  }
});

test('partial responses stay readable when a later call fails', async t => {
  const f = await fixture(t);
  let calls = 0;
  const transport = async () => (++calls === 1 ? reply(message()) : reply({}, 529));
  await assert.rejects(execute(f.args, { pins: f.pins, credentials, transport }), /http_error/);
  assert.equal(calls, 2);
  assert.deepEqual((await journal(f.args.state)).map(event => event.event), ['reserved', 'response', 'reserved', 'fatal']);
});

test('an existing lock, empty journal or missing credential never dispatches', async t => {
  const f = await fixture(t);
  const options = { pins: f.pins, transport: forbidden, credentials };
  await assert.rejects(execute(f.args, { ...options, credentials: () => ({}) }), /credential missing/);
  assert.deepEqual(await readdir(f.args.state), []);

  await mkdir(join(f.args.state, 'b7-advanced.lock'));
  await assert.rejects(execute(f.args, options), /lock exists/);
  assert.deepEqual(await readdir(f.args.state), ['b7-advanced.lock']);

  const state = await f.state('interrupted');
  await writeFile(join(state, 'journal.jsonl'), '');
  await assert.rejects(execute({ ...f.args, state }, options), /prior journal exists/);
  assert.deepEqual(await readdir(state), ['journal.jsonl']);
});
