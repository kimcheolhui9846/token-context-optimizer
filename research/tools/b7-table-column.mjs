// Research only: crop-local table-header rule layered on the #182 unique-pair guard.
import { randomUUID } from 'node:crypto';
import { link, readFile, rm, stat, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { decide } from './b7-lookup-guard.mjs';

const ROWS = 24;
const TRACE_BYTES = 32e6;
const ID = /^q0(?:0[1-9]|[1-3][0-9]|4[0-8])$/;
const PAGE_ID = /^p(?:0[1-9]|1[0-9]|2[0-4])$/;
const SHA256 = /^[0-9a-f]{64}$/;
const ERROR_CODE = /^[a-z0-9_]+$/;

function ensure(condition, code) {
  if (!condition) throw new Error(code);
}

const isRecord = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const hasArea = ({ box }) => box[2] > 0 && box[3] > 0;
const right = ({ box }) => box[0] + box[2];
const bottom = ({ box }) => box[1] + box[3];

function overlapsEnough(first, second) {
  const overlap = Math.min(bottom(first), bottom(second)) - Math.max(first.box[1], second.box[1]);
  return overlap * 2 >= Math.min(first.box[3], second.box[3]);
}

// Called only after the legacy matcher reported exactly one pair. Each two-word
// probe reuses that matcher, so eligibility cannot drift from #182.
function findUniquePair(question, words) {
  const target = question.slice(question.lastIndexOf(' ') + 1, -1);
  const matches = [];
  for (const label of words.filter(({ text }) => text.trim() === target)) {
    for (const number of words) {
      if (number === label) continue;
      const probe = decide({ question, firstKind: 'crop', words: [label, number] });
      if (probe.pairCount === 1) matches.push({ label, number });
    }
  }
  ensure(matches.length === 1, 'pair_identification_failed');
  return matches[0];
}

function qualifies(site, units, label, number) {
  const rowTop = Math.min(label.box[1], number.box[1]);
  return units.box[0] >= right(site)
    && overlapsEnough(site, units)
    && bottom(site) <= rowTop
    && bottom(units) <= rowTop
    && Math.abs(label.box[0] - site.box[0]) <= site.box[2] / 2
    && Math.abs(number.box[0] - units.box[0]) <= units.box[2] / 2;
}

export function decideColumn(input) {
  // The legacy matcher rejects extra input fields and malformed words.
  const legacy = decide(input);
  if (legacy.reason !== 'unique_pair') {
    return { action: legacy.action, reason: legacy.reason, headerPairCount: null };
  }

  const { question, words } = input;
  const { label, number } = findUniquePair(question, words);
  const visible = words.filter(hasArea);
  const sites = visible.filter(({ text }) => text.trim() === 'SITE');
  const unitsWords = visible.filter(({ text }) => text.trim() === 'UNITS');
  let headerPairCount = 0;
  for (const site of sites) {
    for (const units of unitsWords) {
      if (qualifies(site, units, label, number)) headerPairCount += 1;
    }
  }
  if (headerPairCount === 1) return { action: 'keep', reason: 'table_column_match', headerPairCount };
  const reason = headerPairCount === 0 ? 'no_table_header' : 'ambiguous_table_header';
  return { action: 'fallback', reason, headerPairCount };
}

function columnRow(row) {
  ensure(isRecord(row), 'trace_row_invalid');
  const { id, pageId, sourceSha256, firstSha256, question, firstKind, words, action, reason, pairCount } = row;
  ensure(typeof id === 'string' && ID.test(id), 'trace_id_invalid');
  ensure(typeof pageId === 'string' && PAGE_ID.test(pageId), 'trace_page_invalid');
  ensure([sourceSha256, firstSha256].every((hash) => typeof hash === 'string' && SHA256.test(hash)), 'trace_hash_invalid');
  ensure(Array.isArray(words), 'trace_words_invalid');
  ensure(firstKind !== 'original' || words.length === 0, 'trace_original_has_words');

  let decision;
  if (reason === 'ocr_error') {
    // A failed OCR call is distinct from a successful call that found no words.
    ensure(firstKind === 'crop' && words.length === 0 && action === 'fallback' && pairCount === null,
      'trace_ocr_error_invalid');
    decide({ question, firstKind, words: [] });
    decision = { action: 'fallback', reason: 'ocr_error', headerPairCount: null };
  } else {
    const legacy = decide({ question, firstKind, words });
    ensure(legacy.action === action && legacy.reason === reason && legacy.pairCount === pairCount,
      'trace_legacy_mismatch');
    decision = decideColumn({ question, firstKind, words });
  }

  return {
    id,
    pageId,
    sourceSha256,
    firstSha256,
    action: decision.action,
    reason: decision.reason,
    headerPairCount: decision.headerPairCount,
  };
}

export function processTrace(text) {
  const lines = text.split('\n');
  if (lines.at(-1) === '') lines.pop();
  ensure(lines.length === ROWS, 'trace_row_count_invalid');
  const rows = lines.map((line) => {
    try {
      return JSON.parse(line);
    } catch {
      // Parser messages can quote trace data, so they are not propagated.
      throw new Error('trace_json_invalid');
    }
  });
  const decisions = rows.map(columnRow);
  for (const key of ['id', 'pageId', 'sourceSha256']) {
    ensure(new Set(decisions.map((decision) => decision[key])).size === ROWS, 'trace_identity_duplicate');
  }
  return decisions;
}

function parseArgs(argv) {
  ensure(argv.length === 4, 'arguments_invalid');
  const options = new Map([[argv[0], argv[1]], [argv[2], argv[3]]]);
  ensure(options.size === 2 && options.get('--trace') && options.get('--out'), 'arguments_invalid');
  return { trace: resolve(options.get('--trace')), out: resolve(options.get('--out')) };
}

// A hard link publishes the complete file atomically and never replaces a target.
async function publish(path, content) {
  const temporary = `${path}.${randomUUID()}.tmp`;
  try {
    await writeFile(temporary, content, { flag: 'wx' });
    try {
      await link(temporary, path);
    } catch (error) {
      if (error.code === 'EEXIST') throw new Error('output_exists');
      throw error;
    }
  } finally {
    await rm(temporary, { force: true });
  }
}

export async function runCli(argv) {
  const { trace, out } = parseArgs(argv);
  const info = await stat(trace);
  ensure(info.isFile() && info.size <= TRACE_BYTES, 'trace_file_invalid');
  const decisions = processTrace(await readFile(trace, 'utf8'));
  await publish(out, decisions.map((decision) => `${JSON.stringify(decision)}\n`).join(''));
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  runCli(process.argv.slice(2)).catch((error) => {
    console.error(ERROR_CODE.test(error.message) ? error.message : 'io_error');
    process.exitCode = 1;
  });
}
