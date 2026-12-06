import { createHash } from "node:crypto";
import { basename } from "node:path";

import { classifyContext, lossyCompressionAllowed } from "./policy.js";
import { readBoundedFile } from "./read-bounded-file.js";
import { estimateTextTokens } from "./token-estimator.js";
import type { ArtifactRecord, CommonResponseFields, SourceLine } from "./types.js";

export interface ArtifactStore {
  get(artifactId: string): ArtifactRecord | undefined;
  put(record: ArtifactRecord): void;
}

const DEFAULT_MAX_ESTIMATED_BYTES = 256 * 1024 * 1024;
const COMPACT_LINE_THRESHOLD = 16_384;

type ArtifactMetadata = Omit<ArtifactRecord, "content" | "sourceMap">;
type TextSourceMap = SourceLine[] | CompactSourceMap;
type CompactArtifactRecord = Omit<ArtifactRecord, "sourceMap"> & { sourceMap: CompactSourceMap };
type StoredArtifact = ArtifactRecord | CompactArtifactRecord;
type ArtifactLookup = (artifactId: string) => StoredArtifact | undefined;
type ArtifactPayload = { record: ArtifactRecord; compact?: false }
  | { record: CompactArtifactRecord; compact: true };
type ArtifactEntry = ArtifactPayload & { weight: number };

let lookupSessionArtifact: ArtifactLookup;
let putSessionArtifact: (payload: ArtifactPayload) => void;

// Process-local text artifact store with an estimated-bytes soft bound (S-10).
// Each record is weighed once at put time as 2 * byteLength + 160 * lineCount + 32768
// bytes; later mutation of the record is not re-weighed. Entries are kept in LRU order:
// a get hit and a re-put of the same ID make the entry the most recent, a get miss
// changes nothing. When the estimated total exceeds the bound, the least recently used
// entries are evicted, but the record just put is never evicted, so a record larger than
// the bound stays alone until the next put. The bound covers stored estimates only; it
// is not a heap or RSS cap (indexing transients, concurrent indexing and references held
// outside the store are not counted). Evicted IDs read as missing and must be reindexed.
export class MemoryArtifactStore implements ArtifactStore {
  private readonly entries = new Map<string, ArtifactEntry>();
  private readonly maxEstimatedBytes: number;
  private totalEstimatedBytes = 0;

  static {
    // Only the session tools can access compact records without promoting them.
    lookupSessionArtifact = (artifactId) => defaultArtifactStore.#touch(artifactId)?.record;
    putSessionArtifact = (payload) => defaultArtifactStore.#putStored(payload);
  }

  constructor(options?: { maxEstimatedBytes?: number }) {
    if (options === undefined) {
      this.maxEstimatedBytes = DEFAULT_MAX_ESTIMATED_BYTES;
      return;
    }
    if (options === null || typeof options !== "object" || Array.isArray(options)) {
      throw new Error("MemoryArtifactStore options must be an object");
    }
    const max = options.maxEstimatedBytes;
    if (max === undefined) {
      this.maxEstimatedBytes = DEFAULT_MAX_ESTIMATED_BYTES;
      return;
    }
    if (!Number.isSafeInteger(max) || max <= 0) {
      throw new Error("maxEstimatedBytes must be a positive safe integer");
    }
    this.maxEstimatedBytes = max;
  }

  get(artifactId: string): ArtifactRecord | undefined {
    const entry = this.#touch(artifactId);
    if (!entry) return undefined;
    if (!entry.compact) return entry.record;

    const { record } = entry;
    const promoted = { ...record, sourceMap: record.sourceMap.materialize() };
    // All future lookups share the caller's mutable record. Its original LRU weight still applies.
    this.entries.set(artifactId, { record: promoted, weight: entry.weight });
    return promoted;
  }

  #touch(artifactId: string): ArtifactEntry | undefined {
    const entry = this.entries.get(artifactId);
    if (!entry) return undefined;
    this.entries.delete(artifactId);
    this.entries.set(artifactId, entry);
    return entry;
  }

  put(record: ArtifactRecord): void {
    this.#putStored({ record });
  }

  #putStored(payload: ArtifactPayload): void {
    // Validate before any state change so a rejected put leaves entries, order and total intact.
    const { record } = payload;
    const { byteLength, lineCount } = record;
    if (!Number.isSafeInteger(byteLength) || byteLength < 0 || !Number.isSafeInteger(lineCount) || lineCount < 0) {
      throw new Error("Artifact record byteLength and lineCount must be non-negative safe integers");
    }
    const weight = 2 * byteLength + 160 * lineCount + 32768;
    if (!Number.isSafeInteger(weight)) {
      throw new Error("Artifact record estimated weight must be a safe integer");
    }

    const previous = this.entries.get(record.artifactId);
    if (previous) {
      this.totalEstimatedBytes -= previous.weight;
      this.entries.delete(record.artifactId);
    }
    this.entries.set(record.artifactId, { ...payload, weight });
    this.totalEstimatedBytes += weight;

    // The new entry is the most recent, so with size > 1 the oldest is never the new one.
    while (this.totalEstimatedBytes > this.maxEstimatedBytes && this.entries.size > 1) {
      const [oldestId, oldest] = this.entries.entries().next().value!;
      this.entries.delete(oldestId);
      this.totalEstimatedBytes -= oldest.weight;
    }
  }
}

export const defaultArtifactStore = new MemoryArtifactStore();

type IndexArtifactInput = {
  path: string;
  store?: ArtifactStore;
  allowedRoots?: string[];
  maxBytes?: number;
};

export async function indexArtifact(input: IndexArtifactInput): Promise<ArtifactRecord> {
  const { content, ...metadata } = await readTextArtifact(input);
  const sourceMap = buildSourceMap(content);
  const record = { ...metadata, lineCount: sourceMap.length, content, sourceMap };
  (input.store ?? defaultArtifactStore).put(record);
  return record;
}

async function readTextArtifact(input: IndexArtifactInput): Promise<Omit<ArtifactMetadata, "lineCount"> & { content: string }> {
  const bounded = await readBoundedFile({
    path: input.path,
    allowedRoots: input.allowedRoots ?? [process.cwd()],
    maxBytes: input.maxBytes ?? 10 * 1024 * 1024,
  });
  const absolutePath = bounded.canonicalPath;
  const buffer = bounded.bytes;
  const content = decodeUtf8Strict(buffer);
  const sha256 = createHash("sha256").update(buffer).digest("hex");
  const identityHash = createHash("sha256")
    .update(`${absolutePath}\0${sha256}`, "utf8")
    .digest("hex");
  return {
    artifactId: `artifact_${identityHash.slice(0, 16)}`,
    path: absolutePath,
    sha256,
    byteLength: buffer.byteLength,
    content,
  };
}

type QueryArtifactInput = {
  artifactId: string;
  query: string;
  maxTokens: number;
  contextLines?: number;
  maxExcerpts?: number;
  store?: ArtifactStore;
};

type QueryArtifactResponse = CommonResponseFields & {
  excerpts: QueryExcerpt[];
  moreMatches?: { count: number; lines: number[] };
};

export function queryArtifact(input: QueryArtifactInput): QueryArtifactResponse {
  return queryStoredArtifact(input, (id) => (input.store ?? defaultArtifactStore).get(id));
}

function queryStoredArtifact(input: Omit<QueryArtifactInput, "store">, lookup: ArtifactLookup): QueryArtifactResponse {
  const requestedMaxExcerpts = input.maxExcerpts;
  if (
    requestedMaxExcerpts !== undefined &&
    (typeof requestedMaxExcerpts !== "number" ||
      !Number.isInteger(requestedMaxExcerpts) ||
      requestedMaxExcerpts < 1 ||
      requestedMaxExcerpts > 20)
  ) {
    throw new Error("maxExcerpts must be an integer from 1 to 20");
  }
  const maxExcerpts = requestedMaxExcerpts ?? 5;
  const requestedContextLines = input.contextLines;
  if (
    requestedContextLines !== undefined &&
    (typeof requestedContextLines !== "number" ||
      !Number.isSafeInteger(requestedContextLines) ||
      requestedContextLines < 0)
  ) {
    throw new Error("contextLines must be a non-negative safe integer");
  }
  const artifact = requireArtifact(lookup, input.artifactId);
  const contextLines = requestedContextLines ?? 2;
  const match = findBestLines(artifact.sourceMap, input.query);
  if ("reason" in match) {
    return {
      ...commonFields(artifact, 0, [match.warning], match.reason),
      excerpts: [],
    };
  }
  const anchors = match.indices;
  const firstSpan = fitCompleteLineSpan(
    artifact,
    Math.max(0, anchors[0] - contextLines),
    anchors[0],
    Math.min(artifact.sourceMap.length - 1, anchors[0] + contextLines),
    input.maxTokens,
  );
  const intervals: Span[] = firstSpan ? [firstSpan] : [];
  let acceptedCost = firstSpan ? totalSpanTokens(artifact, intervals) : 0;

  if (maxExcerpts === 1) {
    const response = buildQueryResponse(artifact, intervals);
    const moreMatches = anchors.length > 1 ? omittedMatches(anchors, intervals) : undefined;
    if (response.excerpts.length === 0) {
      return {
        ...commonFields(artifact, 0, ["complete_span_required"], "source_span_exceeds_budget"),
        excerpts: [],
        ...(moreMatches ? { moreMatches } : {}),
      };
    }
    return { ...response, ...(moreMatches ? { moreMatches } : {}) };
  }

  for (let index = 1; index < anchors.length; index += 1) {
    const anchor = anchors[index];
    const lastSpan = intervals[intervals.length - 1];
    if (intervals.length >= maxExcerpts && anchor - contextLines > lastSpan.endIndex) {
      break;
    }
    if (intervals.some((span) => anchor >= span.startIndex && anchor <= span.endIndex)) {
      continue;
    }
    const candidate = fitAdditionalSpan(
      artifact,
      anchor,
      contextLines,
      intervals,
      input.maxTokens,
      maxExcerpts,
      acceptedCost,
    );
    if (candidate) {
      mergeSpan(intervals, candidate);
      acceptedCost = totalSpanTokens(artifact, intervals);
    }
  }

  if (intervals.length === 0) {
    const moreMatches = anchors.length > 1 ? omittedMatches(anchors, intervals) : undefined;
    return {
      ...commonFields(
        artifact,
        0,
        ["complete_span_required"],
        "source_span_exceeds_budget",
      ),
      excerpts: [],
      ...(moreMatches ? { moreMatches } : {}),
    };
  }

  const response = buildQueryResponse(artifact, intervals);
  const moreMatches = omittedMatches(anchors, intervals);
  return { ...response, ...(moreMatches ? { moreMatches } : {}) };
}

type Span = { startIndex: number; endIndex: number };
type QueryExcerpt = {
  text: string;
  sourceMap: {
    path: string;
    startLine: number;
    endLine: number;
    startByte: number;
    endByte: number;
    completeSpan: boolean;
  };
};

function buildQueryResponse(
  artifact: StoredArtifact,
  intervals: Span[],
): CommonResponseFields & { excerpts: QueryExcerpt[] } {
  const lines = artifact.sourceMap;
  const excerpts = intervals.map((span) => {
    const text = renderSpanText(lines, span.startIndex, span.endIndex);
    const compact = lines instanceof CompactSourceMap;
    return {
      text,
      sourceMap: {
        path: artifact.path,
        startLine: span.startIndex + 1,
        endLine: span.endIndex + 1,
        startByte: compact ? lines.startByte(span.startIndex) : lines[span.startIndex].startByte,
        endByte: compact ? lines.endByte(span.endIndex) : lines[span.endIndex].endByte,
        completeSpan: true,
      },
    };
  });
  return {
    ...commonFields(artifact, excerpts.reduce((sum, excerpt) => sum + estimateTextTokens(excerpt.text), 0), [], null),
    excerpts,
  };
}

function omittedMatches(anchors: number[], intervals: Span[]): { count: number; lines: number[] } | undefined {
  const lines: number[] = [];
  let count = 0;
  let interval = 0;
  for (const anchor of anchors) {
    while (interval < intervals.length && anchor > intervals[interval].endIndex) interval += 1;
    if (interval < intervals.length && anchor >= intervals[interval].startIndex) continue;
    count += 1;
    if (lines.length < 20) lines.push(anchor + 1);
  }
  return count === 0 ? undefined : { count, lines };
}

function fitAdditionalSpan(
  artifact: StoredArtifact,
  anchor: number,
  contextLines: number,
  accepted: Span[],
  maxTokens: number,
  maxExcerpts: number,
  acceptedCost: number,
): Span | null {
  let startIndex = Math.max(0, anchor - contextLines);
  let endIndex = Math.min(artifact.sourceMap.length - 1, anchor + contextLines);
  const remaining = maxTokens - acceptedCost;
  const anchorCost = estimateTextTokens(lineText(artifact.sourceMap, anchor));
  const disjoint = accepted.length === 0 || startIndex > accepted[accepted.length - 1].endIndex;
  if (disjoint && anchorCost > remaining) return null;
  while (startIndex <= endIndex) {
    const candidate = { startIndex, endIndex };
    const overlaps = accepted.some((span) => candidate.startIndex <= span.endIndex && candidate.endIndex >= span.startIndex);
    const merged = mergeSpans([...accepted, candidate]);
    if ((overlaps || accepted.length < maxExcerpts) && totalSpanTokens(artifact, merged) <= maxTokens) {
      return candidate;
    }
    if (startIndex === endIndex) break;
    if (anchor - startIndex >= endIndex - anchor && startIndex < anchor) startIndex += 1;
    else if (endIndex > anchor) endIndex -= 1;
    else startIndex += 1;
  }
  return null;
}

function mergeSpan(intervals: Span[], candidate: Span): void {
  intervals.splice(0, intervals.length, ...mergeSpans([...intervals, candidate]));
}

function mergeSpans(intervals: Span[]): Span[] {
  const sorted = [...intervals].sort((a, b) => a.startIndex - b.startIndex);
  const merged: Span[] = [];
  for (const span of sorted) {
    const previous = merged[merged.length - 1];
    if (previous && span.startIndex <= previous.endIndex) {
      previous.endIndex = Math.max(previous.endIndex, span.endIndex);
    } else {
      merged.push({ ...span });
    }
  }
  return merged;
}

function totalSpanTokens(artifact: StoredArtifact, intervals: Span[]): number {
  return intervals.reduce((sum, span) => sum + estimateTextTokens(renderSpanText(artifact.sourceMap, span.startIndex, span.endIndex)), 0);
}

type SummarizeArtifactInput = {
  artifactId: string;
  maxTokens: number;
  store?: ArtifactStore;
};

type SummarizeArtifactResponse = CommonResponseFields & {
  summary: string;
  sourceMap: {
    path: string;
    startLine: number;
    endLine: number;
  } | null;
};

export function summarizeArtifact(input: SummarizeArtifactInput): SummarizeArtifactResponse {
  return summarizeStoredArtifact(input, (id) => (input.store ?? defaultArtifactStore).get(id));
}

function summarizeStoredArtifact(input: Omit<SummarizeArtifactInput, "store">, lookup: ArtifactLookup): SummarizeArtifactResponse {
  const artifact = requireArtifact(lookup, input.artifactId);
  const classification = classifyContext(artifact.content);

  if (!lossyCompressionAllowed(classification)) {
    return {
      ...commonFields(
        artifact,
        0,
        ["lossy_summary_blocked", ...classification.warnings],
        fallbackReasonForClassification(classification.mode),
      ),
      summary: "",
      sourceMap: null,
    };
  }

  const lines = artifact.sourceMap;
  const selectedCount = longestFittingSummaryPrefix(lines, input.maxTokens);

  if (selectedCount === 0 && lines.length > 0) {
    return {
      ...commonFields(
        artifact,
        0,
        ["complete_summary_span_required"],
        "summary_span_exceeds_budget",
      ),
      summary: "",
      sourceMap: null,
    };
  }

  const summary = renderSummaryText(lines, selectedCount);
  let omittedMeaningfulLine = false;
  for (let index = selectedCount; index < lines.length; index += 1) {
    if (/\S/u.test(lineText(lines, index))) {
      omittedMeaningfulLine = true;
      break;
    }
  }

  return {
    ...commonFields(
      artifact,
      estimateTextTokens(summary),
      omittedMeaningfulLine ? ["summary_truncated"] : [],
      null,
    ),
    summary,
    sourceMap:
      selectedCount === 0
        ? null
        : {
            path: artifact.path,
            startLine: lines instanceof CompactSourceMap ? 1 : lines[0].line,
            endLine: lines instanceof CompactSourceMap ? selectedCount : lines[selectedCount - 1].line,
          },
  };
}

export const sessionTextArtifacts = {
  async index({ path, allowedRoots }: { path: string; allowedRoots?: string[] }): Promise<ArtifactMetadata & { label: string }> {
    const { content, ...file } = await readTextArtifact({ path, allowedRoots });
    const lineCount = countSourceLines(content);
    const metadata = { ...file, lineCount };
    const snapshot = { ...metadata, content };
    if (lineCount > COMPACT_LINE_THRESHOLD) {
      const sourceMap = new CompactSourceMap(content, lineCount, file.byteLength);
      putSessionArtifact({ record: { ...snapshot, sourceMap }, compact: true });
    } else {
      defaultArtifactStore.put({ ...snapshot, sourceMap: buildSourceMap(content, lineCount) });
    }
    return { ...metadata, label: formatArtifactLabel(file) };
  },

  query(input: Omit<QueryArtifactInput, "store">): QueryArtifactResponse {
    return queryStoredArtifact(input, lookupSessionArtifact);
  },

  summarize(input: Omit<SummarizeArtifactInput, "store">): SummarizeArtifactResponse {
    return summarizeStoredArtifact(input, lookupSessionArtifact);
  },
};

// One forward pass over the content, reporting each line as (start, end, delimiter) in
// order. The next CR and the next LF are each found with indexOf and only searched
// again once the cursor has passed them, so every code unit is scanned at most once per
// delimiter character. CR LF is a single delimiter; a lone CR or LF is its own
// delimiter. Text after the last delimiter becomes a final line only when it is
// non-empty, so a trailing newline never yields a phantom empty line. CR and LF are
// never surrogate halves, so slicing at them cannot split a code point.
function scanLines(
  content: string,
  onLine: (start: number, end: number, delimiter: string) => void,
): void {
  let lineStart = 0;
  let nextLineFeed = content.indexOf("\n");
  let nextCarriageReturn = content.indexOf("\r");

  while (nextLineFeed !== -1 || nextCarriageReturn !== -1) {
    let end: number;
    let delimiter: string;
    if (nextCarriageReturn !== -1 && (nextLineFeed === -1 || nextCarriageReturn < nextLineFeed)) {
      end = nextCarriageReturn;
      delimiter = nextLineFeed === nextCarriageReturn + 1 ? "\r\n" : "\r";
    } else {
      end = nextLineFeed;
      delimiter = "\n";
    }
    onLine(lineStart, end, delimiter);
    lineStart = end + delimiter.length;
    if (nextLineFeed !== -1 && nextLineFeed < lineStart) {
      nextLineFeed = content.indexOf("\n", lineStart);
    }
    if (nextCarriageReturn !== -1 && nextCarriageReturn < lineStart) {
      nextCarriageReturn = content.indexOf("\r", lineStart);
    }
  }
  if (lineStart < content.length) {
    onLine(lineStart, content.length, "");
  }
}

// Two passes of the same scan: the first only counts lines, the second fills an array
// allocated at exactly that length. Growing the array with push instead left spare
// backing-store capacity alive with the artifact (N-33, D2 S4 retained memory).
function countSourceLines(content: string): number {
  let count = 0;
  scanLines(content, () => {
    count += 1;
  });
  return count;
}

function buildSourceMap(content: string, count = countSourceLines(content)): SourceLine[] {
  const lines = new Array<SourceLine>(count);
  let index = 0;
  let byteCursor = 0;
  scanLines(content, (start, end, delimiter) => {
    const text = content.slice(start, end);
    const lineBytes = Buffer.byteLength(text, "utf8");
    lines[index] = {
      line: index + 1,
      startByte: byteCursor,
      endByte: byteCursor + lineBytes,
      text,
      delimiter,
    };
    index += 1;
    byteCursor += lineBytes + delimiter.length; // delimiters are ASCII: 1 byte per unit
  });
  return lines;
}

// Session snapshots exceed the compact threshold but remain under the 10 MiB
// file limit, so both representations of the offsets fit in unsigned 32 bits.
class CompactSourceMap {
  private readonly utf16Starts: Uint32Array;
  private readonly utf8Starts: Uint32Array;

  constructor(private readonly content: string, count: number, byteLength: number) {
    this.utf16Starts = new Uint32Array(count + 1);
    this.utf8Starts = new Uint32Array(count + 1);
    // Strict UTF-8 decode preserves the BOM. Each non-ASCII code point
    // consumes more bytes than UTF-16 code units.
    const ascii = byteLength === content.length;
    let index = 0;
    let byteCursor = 0;
    scanLines(content, (start, end, delimiter) => {
      this.utf16Starts[index] = start;
      this.utf8Starts[index] = byteCursor;
      index += 1;
      byteCursor += (ascii ? end - start : Buffer.byteLength(content.slice(start, end), "utf8"))
        + delimiter.length;
    });
    this.utf16Starts[count] = content.length;
    this.utf8Starts[count] = byteLength;
  }

  get length(): number {
    return this.utf16Starts.length - 1;
  }

  private delimiterWidth(index: number): number {
    const next = this.utf16Starts[index + 1];
    const last = this.content.charCodeAt(next - 1);
    if (last === 13) return 1;
    if (last !== 10) return 0;
    // A two-unit delimiter must lie entirely within this line's offsets.
    return next - this.utf16Starts[index] >= 2 && this.content.charCodeAt(next - 2) === 13 ? 2 : 1;
  }

  startByte(index: number): number {
    return this.utf8Starts[index];
  }

  endByte(index: number): number {
    return this.utf8Starts[index + 1] - this.delimiterWidth(index);
  }

  spanText(startIndex: number, endIndex: number): string {
    const end = this.utf16Starts[endIndex + 1] - this.delimiterWidth(endIndex);
    return this.content.slice(this.utf16Starts[startIndex], end);
  }

  materialize(): SourceLine[] {
    const lines = new Array<SourceLine>(this.length);
    for (let index = 0; index < lines.length; index += 1) {
      const next = this.utf16Starts[index + 1];
      const width = this.delimiterWidth(index);
      lines[index] = {
        line: index + 1,
        startByte: this.utf8Starts[index],
        endByte: this.utf8Starts[index + 1] - width,
        text: this.content.slice(this.utf16Starts[index], next - width),
        delimiter: this.content.slice(next - width, next),
      };
    }
    return lines;
  }
}

function lineText(lines: TextSourceMap, index: number): string {
  return lines instanceof CompactSourceMap ? lines.spanText(index, index) : lines[index].text;
}

function findBestLines(
  lines: TextSourceMap,
  query: string,
): { indices: number[] } | { reason: string; warning: string } {
  const { terms, weights } = weightedQueryTerms(query);
  if (terms.length === 0) {
    return {
      reason: "no_query_terms",
      warning: "query_has_no_searchable_terms",
    };
  }

  let bestScore = 0;
  const indices: number[] = [];
  const matchLine = (text: string, index: number) => {
    const score = scoreLine(normalizeSearchText(text), terms, weights);
    if (score === 0) return;
    if (score > bestScore) {
      bestScore = score;
      indices.length = 0;
      indices.push(index);
    } else if (score === bestScore) {
      indices.push(index);
    }
  };
  if (lines instanceof CompactSourceMap) {
    for (let index = 0; index < lines.length; index += 1) {
      matchLine(lines.spanText(index, index), index);
    }
  } else {
    lines.forEach((line, index) => matchLine(line.text, index));
  }

  if (bestScore === 0) {
    return {
      reason: "no_query_match",
      warning: "query_terms_not_found",
    };
  }

  return { indices };
}

function scoreLine(lower: string, terms: string[], weights?: number[]): number {
  if (terms.length === 1) return lower.includes(terms[0]) ? (weights?.[0] ?? 1) : 0;

  let score = 0;
  if (weights) {
    for (let index = 0; index < terms.length; index += 1) {
      if (lower.includes(terms[index])) score += weights[index];
    }
  } else {
    for (let index = 0; index < terms.length; index += 1) {
      if (lower.includes(terms[index])) score += 1;
    }
  }
  return score;
}

function longestFittingSummaryPrefix(
  lines: TextSourceMap,
  maxTokens: number,
): number {
  if (lines.length === 0) return 0;

  let low = 0;
  let probe = 1;
  // Adding a complete line with LF cannot reduce the estimator. Bracket the
  // first overflow, then find the same prefix as the uncapped greedy loop.
  let probeFits = fitsSummaryPrefix(lines, probe, maxTokens);
  while (probe < lines.length && probeFits) {
    low = probe;
    probe = Math.min(lines.length, probe * 2);
    probeFits = fitsSummaryPrefix(lines, probe, maxTokens);
  }
  if (probeFits) {
    return probe;
  }
  let high = probe - 1;

  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (fitsSummaryPrefix(lines, middle, maxTokens)) low = middle;
    else high = middle - 1;
  }
  return low;
}

function fitsSummaryPrefix(
  lines: TextSourceMap,
  count: number,
  maxTokens: number,
): boolean {
  // Keep the greedy loop's comparison semantics for direct core NaN callers.
  return !(estimateTextTokens(renderSummaryText(lines, count)) > maxTokens);
}

function renderSummaryText(lines: TextSourceMap, count: number): string {
  if (count === 0) return "";
  if (lines instanceof CompactSourceMap) return lines.spanText(0, count - 1).replace(/\r\n?/g, "\n");
  return lines.slice(0, count)
    .map((line, index) => (index === count - 1 ? line.text : `${line.text}\n`))
    .join("");
}

function fitCompleteLineSpan(
  artifact: StoredArtifact,
  requestedStartIndex: number,
  bestLine: number,
  requestedEndIndex: number,
  maxTokens: number,
): { startIndex: number; endIndex: number } | null {
  let startIndex = requestedStartIndex;
  let endIndex = requestedEndIndex;

  while (startIndex <= endIndex) {
    const candidate = renderSpanText(artifact.sourceMap, startIndex, endIndex);
    if (estimateTextTokens(candidate) <= maxTokens) {
      return { startIndex, endIndex };
    }

    if (startIndex === endIndex) {
      return null;
    }

    if (bestLine - startIndex >= endIndex - bestLine && startIndex < bestLine) {
      startIndex += 1;
    } else if (endIndex > bestLine) {
      endIndex -= 1;
    } else {
      startIndex += 1;
    }
  }

  return null;
}

function renderSpanText(
  lines: TextSourceMap,
  startIndex: number,
  endIndex: number,
): string {
  if (lines instanceof CompactSourceMap) return lines.spanText(startIndex, endIndex);
  return lines
    .slice(startIndex, endIndex + 1)
    .map((line, index, lines) =>
      index === lines.length - 1 ? line.text : `${line.text}${line.delimiter}`,
    )
    .join("");
}

function weightedQueryTerms(text: string): { terms: string[]; weights?: number[] } {
  // A term starts with a letter, number or _./:- and keeps following combining marks
  // (\p{M}), so Indic/Arabic/Hebrew/Thai words stay whole. A mark never starts a term:
  // a stand-alone mark, or a variation selector after an emoji (a non-term character),
  // does not become its own term. Marks after a term character are kept, e.g. the
  // selector and keycap mark after a digit stay in that digit's term.
  const terms = normalizeSearchText(text).match(/[\p{L}\p{N}_./:-][\p{L}\p{M}\p{N}_./:-]*/gu) ?? [];
  if (terms.length < 2) return { terms };

  const counts = new Map<string, number>();
  for (const term of terms) counts.set(term, (counts.get(term) ?? 0) + 1);
  if (counts.size === terms.length) return { terms };
  // Each original occurrence contributes one point when its normalized term matches.
  return { terms: [...counts.keys()], weights: [...counts.values()] };
}

function normalizeSearchText(text: string): string {
  return text.normalize("NFKC").toLocaleLowerCase();
}

function decodeUtf8Strict(buffer: Buffer): string {
  try {
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(buffer);
  } catch {
    throw new Error("Artifact must be valid UTF-8 text");
  }
}

function commonFields(
  artifact: ArtifactMetadata,
  estimatedTokens: number,
  warnings: string[],
  fallbackReason: string | null,
): CommonResponseFields {
  return {
    artifactId: artifact.artifactId,
    sha256: artifact.sha256,
    estimatedTokens,
    confidence: "low",
    warnings,
    fallbackReason,
  };
}

function requireArtifact(lookup: ArtifactLookup, artifactId: string): StoredArtifact {
  const artifact = lookup(artifactId);
  if (!artifact) {
    throw new Error(`Artifact not indexed: ${artifactId}`);
  }
  return artifact;
}

export function artifactLabel(record: ArtifactRecord): string {
  return formatArtifactLabel(record);
}

function formatArtifactLabel(record: Pick<ArtifactRecord, "path" | "sha256">): string {
  return `${basename(record.path)} ${record.sha256.slice(0, 12)}`;
}

function fallbackReasonForClassification(mode: string): string {
  if (mode === "exact") {
    return "exact_content_requires_source";
  }
  if (mode === "visual") {
    return "visual_content_requires_source";
  }
  return "unknown_content_requires_source";
}
