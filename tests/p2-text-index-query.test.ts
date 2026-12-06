import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import {
  defaultArtifactStore,
  indexArtifact,
  MemoryArtifactStore,
  queryArtifact,
  sessionTextArtifacts,
  summarizeArtifact,
} from "../src/core/artifacts.js";
import type { ArtifactRecord } from "../src/core/types.js";

// Regression suite for the session text artifact entrypoints (the ones the MCP tools call).
// Every expectation compares the session entrypoints against the ordinary public reference
// (indexArtifact/queryArtifact/summarizeArtifact on an isolated MemoryArtifactStore) indexed
// from the same filesystem path, so the two produce the same artifactId and the same output.

type QueryOptions = { query: string; maxTokens: number; contextLines?: number; maxExcerpts?: number };

const DEFAULT_STORE_MAX_ESTIMATED_BYTES = 256 * 1024 * 1024;

let fixtureRoot: string;
let fixtureCounter = 0;

beforeAll(() => {
  fixtureRoot = mkdtempSync(join(tmpdir(), "p2-text-index-query-"));
});

afterAll(() => {
  rmSync(fixtureRoot, { recursive: true, force: true });
});

function writeFixture(content: string | Buffer, name?: string): string {
  fixtureCounter += 1;
  const dir = join(fixtureRoot, `case-${fixtureCounter}`);
  mkdirSync(dir);
  const path = join(dir, name ?? "fixture.txt");
  writeFileSync(path, content);
  return path;
}

async function indexReference(path: string): Promise<{ record: ArtifactRecord; store: MemoryArtifactStore }> {
  const store = new MemoryArtifactStore();
  const record = await indexArtifact({ path, store, allowedRoots: [fixtureRoot] });
  return { record, store };
}

async function indexSession(path: string) {
  return sessionTextArtifacts.index({ path, allowedRoots: [fixtureRoot] });
}

/** Indexes the same file through the reference and the session, and checks the metadata. */
async function indexBoth(content: string | Buffer) {
  const path = writeFixture(content);
  const { record, store } = await indexReference(path);
  const meta = await indexSession(path);
  expect(meta.artifactId).toBe(record.artifactId);
  expect(meta).toMatchObject({
    byteLength: record.byteLength,
    lineCount: record.lineCount,
    path: record.path,
    sha256: record.sha256,
  });
  return { path, record, store, meta };
}

async function expectSameOutputs(
  record: ArtifactRecord,
  store: MemoryArtifactStore,
  queries: QueryOptions[],
  summaryBudgets: number[] = [5, 200, 1_000_000],
) {
  const artifactId = record.artifactId;
  for (const options of queries) {
    expect(await sessionTextArtifacts.query({ artifactId, ...options }), JSON.stringify(options)).toEqual(
      queryArtifact({ artifactId, ...options, store }),
    );
  }
  for (const maxTokens of summaryBudgets) {
    expect(await sessionTextArtifacts.summarize({ artifactId, maxTokens }), `summary ${maxTokens}`).toEqual(
      summarizeArtifact({ artifactId, maxTokens, store }),
    );
  }
}

const STANDARD_QUERIES: QueryOptions[] = [
  { query: "needle", maxTokens: 4000, contextLines: 2, maxExcerpts: 5 },
  { query: "needle", maxTokens: 12, contextLines: 0, maxExcerpts: 1 },
  { query: "line", maxTokens: 200, maxExcerpts: 3 },
  { query: "needle line", maxTokens: 100, contextLines: 1, maxExcerpts: 20 },
  { query: "absentzzz", maxTokens: 100 },
  { query: "   ", maxTokens: 100 },
];

function buildLines(count: number, delimiter: string, finalDelimiter: boolean): string {
  const lines = Array.from({ length: count }, (_, index) =>
    index === count - 1 ? `needle ${index + 1}` : `line ${index + 1}`,
  );
  return lines.join(delimiter) + (finalDelimiter ? delimiter : "");
}

describe("session text index/query/summarize equals the ordinary reference", () => {
  const lineCounts = [16383, 16384, 16385];
  const delimiters = [
    ["LF", "\n"],
    ["CRLF", "\r\n"],
    ["CR", "\r"],
  ] as const;

  for (const count of lineCounts) {
    for (const [delimiterName, delimiter] of delimiters) {
      for (const finalDelimiter of [true, false]) {
        const label = `${count} lines, ${delimiterName}, ${finalDelimiter ? "with" : "without"} final delimiter`;
        it(label, async () => {
          const { record, store, meta } = await indexBoth(buildLines(count, delimiter, finalDelimiter));
          expect(meta.lineCount).toBe(count);
          await expectSameOutputs(record, store, STANDARD_QUERIES);
        });
      }
    }
  }

  it("handles bounded mixed CR, LF and CRLF delimiters", async () => {
    const cycle = ["\n", "\r\n", "\r", "\r\r\n", "\n\r\n", "\r\n\r"];
    let content = "";
    for (let index = 0; index < 240; index += 1) {
      content += (index === 239 ? "needle row" : `row ${index}`) + cycle[index % cycle.length];
    }
    const { record, store } = await indexBoth(content);
    await expectSameOutputs(record, store, [
      ...STANDARD_QUERIES,
      { query: "row", maxTokens: 60, contextLines: 3, maxExcerpts: 4 },
    ]);
  });

  it("splits adjacent LF + CRLF and CR + CRLF the same way as the reference", async () => {
    const { record, store, meta } = await indexBoth("a\n\r\nb\r\r\nc\rd needle");
    expect(record.sourceMap.map((line) => [line.text, line.delimiter])).toEqual([
      ["a", "\n"],
      ["", "\r\n"],
      ["b", "\r"],
      ["", "\r\n"],
      ["c", "\r"],
      ["d needle", ""],
    ]);
    expect(meta.lineCount).toBe(6);
    await expectSameOutputs(record, store, [
      { query: "needle", maxTokens: 100, contextLines: 5 },
      { query: "b", maxTokens: 100, contextLines: 3, maxExcerpts: 2 },
    ]);
  });

  it("keeps a leading BOM as text and counts its bytes", async () => {
    const { record, store, meta } = await indexBoth("﻿alpha needle\nbeta\n");
    expect(meta.byteLength).toBe(Buffer.byteLength("﻿alpha needle\nbeta\n", "utf8"));
    await expectSameOutputs(record, store, [
      { query: "alpha", maxTokens: 100 },
      { query: "needle beta", maxTokens: 100, maxExcerpts: 2 },
    ]);
  });

  it("handles astral and multilingual text", async () => {
    const { record, store } = await indexBoth(
      ["😀 emoji needle", "한국어 検索 привет", "𝒳 math bold x", "عربى עברית ไทย", "tail 😀😀"].join("\n"),
    );
    await expectSameOutputs(record, store, [
      { query: "привет", maxTokens: 100, contextLines: 0 },
      { query: "검색 検索", maxTokens: 100 },
      { query: "x", maxTokens: 100, contextLines: 0 },
      { query: "😀", maxTokens: 100 },
      { query: "needle", maxTokens: 100, maxExcerpts: 20 },
    ]);
  });

  it("handles fullwidth, case and locale-sensitive I normalization", async () => {
    const { record, store } = await indexBoth(
      ["ＡＢＣ fullwidth", "abc plain", "İstanbul ISTANBUL ıstanbul istanbul", "I i İ ı", "needle"].join("\n"),
    );
    await expectSameOutputs(record, store, [
      { query: "abc", maxTokens: 100, contextLines: 0 },
      { query: "ＡＢＣ", maxTokens: 100, contextLines: 0, maxExcerpts: 5 },
      { query: "istanbul", maxTokens: 100, contextLines: 0, maxExcerpts: 5 },
      { query: "ISTANBUL İstanbul ıstanbul", maxTokens: 100, contextLines: 0, maxExcerpts: 5 },
      { query: "i İ ı I", maxTokens: 100, contextLines: 0, maxExcerpts: 5 },
    ]);
  });

  it("counts duplicate normalized query terms (frozen scoring expectation)", async () => {
    const { record, store } = await indexBoth("foo only\nbar only\nnothing here\n");
    for (const query of ["foo foo", "foo foo bar", "FOO ＦＯＯ bar"]) {
      const options = { query, maxTokens: 100, contextLines: 0, maxExcerpts: 5 };
      const expected = queryArtifact({ artifactId: record.artifactId, ...options, store });
      // Every matching occurrence contributes one point; only the winning lines are public.
      expect(expected.excerpts.map((excerpt) => [excerpt.text, excerpt.sourceMap.startLine])).toEqual([
        ["foo only", 1],
      ]);
      expect(expected.moreMatches).toBeUndefined();
      expect(await sessionTextArtifacts.query({ artifactId: record.artifactId, ...options })).toEqual(expected);
    }
  });

  it("reports unknown ids like the reference", async () => {
    await expect(
      Promise.resolve().then(() => sessionTextArtifacts.query({ artifactId: "artifact_missing", query: "x", maxTokens: 10 })),
    ).rejects.toThrow(/Artifact not indexed: artifact_missing/);
    await expect(
      Promise.resolve().then(() => sessionTextArtifacts.summarize({ artifactId: "artifact_missing", maxTokens: 10 })),
    ).rejects.toThrow(/Artifact not indexed: artifact_missing/);
  });
});

describe("changing files and ids", () => {
  it("derives the id from path and content, and keeps indexed content after the file changes", async () => {
    const path = writeFixture("first needle\n");
    const first = await indexSession(path);
    const reference = await indexReference(path);
    expect(first.artifactId).toBe(reference.record.artifactId);

    // Same path and bytes: same id.
    expect((await indexSession(path)).artifactId).toBe(first.artifactId);

    writeFileSync(path, "second changed needle\nmore\n");
    const second = await indexSession(path);
    const secondReference = await indexReference(path);
    expect(second.artifactId).not.toBe(first.artifactId);
    expect(second.sha256).not.toBe(first.sha256);
    expect(second.artifactId).toBe(secondReference.record.artifactId);

    // The first version stays queryable and unchanged although the file on disk changed.
    await expectSameOutputs(reference.record, reference.store, [{ query: "first", maxTokens: 100 }]);
    await expectSameOutputs(secondReference.record, secondReference.store, [{ query: "changed", maxTokens: 100 }]);
  });

  it("gives identical content at different paths different ids", async () => {
    const one = await indexBoth("same needle\n");
    const two = await indexBoth("same needle\n");
    expect(one.meta.sha256).toBe(two.meta.sha256);
    expect(one.meta.artifactId).not.toBe(two.meta.artifactId);
  });
});

describe("public get materialization and live sourceMap", () => {
  const CONTENT = "\uFEFFalpha line\nbeta needle\r\ngamma é\n\u{1F600} delta\r"
    + "filler\n".repeat(16_384) + "\n\r\n\r\r\nlast";

  it("answers session queries before any public get materializes the record", async () => {
    const { record, store } = await indexBoth(CONTENT);
    await expectSameOutputs(record, store, STANDARD_QUERIES);
  });

  it("materializes all five sourceMap fields and a stable live object after index", async () => {
    const { record, meta } = await indexBoth(CONTENT);
    const materialized = defaultArtifactStore.get(meta.artifactId);
    expect(materialized).toBeDefined();
    expect(materialized).toMatchObject({
      artifactId: record.artifactId,
      path: record.path,
      sha256: record.sha256,
      byteLength: record.byteLength,
      lineCount: record.lineCount,
      content: record.content,
    });
    expect(materialized!.sourceMap).toEqual(record.sourceMap);
    expect(Object.getOwnPropertyDescriptor(materialized, "sourceMap")?.value).toBe(materialized!.sourceMap);
    for (const line of materialized!.sourceMap.slice(-5)) {
      expect(Object.keys(line).sort()).toEqual(["delimiter", "endByte", "line", "startByte", "text"]);
    }
    // A second public get returns the same live object, and so does its sourceMap.
    const again = defaultArtifactStore.get(meta.artifactId)!;
    expect(again).toBe(materialized);
    expect(again.sourceMap).toBe(materialized!.sourceMap);
  });

  it("answers the same after a direct get happened before the session queries", async () => {
    const { record, store, meta } = await indexBoth(CONTENT);
    defaultArtifactStore.get(meta.artifactId);
    await expectSameOutputs(record, store, STANDARD_QUERIES);
  });

  it("applies in-place sourceMap mutation to later session queries and summaries", async () => {
    const { record, store, meta } = await indexBoth(CONTENT);
    const live = defaultArtifactStore.get(meta.artifactId)!;
    live.sourceMap[0].text = "zzmutated unique";
    record.sourceMap[0].text = "zzmutated unique"; // same edit on the reference record
    await expectSameOutputs(record, store, [
      { query: "zzmutated", maxTokens: 100, contextLines: 0 },
      { query: "alpha", maxTokens: 100 },
    ]);
    const result = await sessionTextArtifacts.query({ artifactId: meta.artifactId, query: "zzmutated", maxTokens: 100, contextLines: 0 });
    expect(result.excerpts.map((excerpt: { text: string }) => excerpt.text)).toEqual(["zzmutated unique"]);
  });

  it("applies replacing the sourceMap array to later session queries and summaries", async () => {
    const { record, store, meta } = await indexBoth(CONTENT);
    const live = defaultArtifactStore.get(meta.artifactId)!;
    const replacement = [{ line: 1, startByte: 0, endByte: 12, text: "replacedterm", delimiter: "" }];
    live.sourceMap = replacement;
    record.sourceMap = replacement.map((line) => ({ ...line }));
    await expectSameOutputs(record, store, [
      { query: "replacedterm", maxTokens: 100 },
      { query: "beta", maxTokens: 100 },
    ]);
    const result = await sessionTextArtifacts.query({ artifactId: meta.artifactId, query: "replacedterm", maxTokens: 100 });
    expect(result.excerpts).toHaveLength(1);
  });

  it("detaches a previously materialized object when the file is reindexed", async () => {
    const { path, record, store, meta } = await indexBoth(CONTENT);
    const old = defaultArtifactStore.get(meta.artifactId)!;
    await indexSession(path);
    const current = defaultArtifactStore.get(meta.artifactId)!;
    expect(current).not.toBe(old);

    old.sourceMap[0].text = "zzdetached";
    await expectSameOutputs(record, store, [
      { query: "zzdetached", maxTokens: 100 },
      { query: "alpha", maxTokens: 100 },
    ]);
  });

  it("detaches a materialized object on public put and serves the put record", async () => {
    const { record, meta } = await indexBoth(CONTENT);
    const old = defaultArtifactStore.get(meta.artifactId)!;
    const replacement: ArtifactRecord = {
      ...record,
      content: record.content.replace("alpha", "omega"),
      sourceMap: record.sourceMap.map((line) => ({ ...line, text: line.text.replace("alpha", "omega") })),
    };
    defaultArtifactStore.put(replacement);
    expect(defaultArtifactStore.get(meta.artifactId)).toBe(replacement);

    const reference = new MemoryArtifactStore();
    reference.put(replacement);
    old.sourceMap[0].text = "zzdetached";
    await expectSameOutputs(replacement, reference, [
      { query: "omega", maxTokens: 100 },
      { query: "zzdetached", maxTokens: 100 },
    ]);
  });

  it("returns a publicly supplied record without invoking its sourceMap getter", async () => {
    const { record } = await indexReference(writeFixture(CONTENT));
    const rows = record.sourceMap;
    let reads = 0;
    Object.defineProperty(record, "sourceMap", {
      get() {
        reads += 1;
        return rows;
      },
    });
    defaultArtifactStore.put(record);
    expect(defaultArtifactStore.get(record.artifactId)).toBe(record);
    expect(reads).toBe(0);
  });

  it("serves records put publicly without a session index", async () => {
    const path = writeFixture(CONTENT);
    const { record, store } = await indexReference(path);
    defaultArtifactStore.put(record);
    await expectSameOutputs(record, store, STANDARD_QUERIES);
  });
});

describe("LRU weight and recency on the default store", () => {
  let syntheticCounter = 0;

  function weightOf(record: Pick<ArtifactRecord, "byteLength" | "lineCount">): number {
    return 2 * record.byteLength + 160 * record.lineCount + 32768;
  }

  /** Cheap record whose only meaningful parts are its declared byteLength/lineCount. */
  function synthetic(byteLength: number, lineCount = 0): ArtifactRecord {
    syntheticCounter += 1;
    const id = `artifact_synthetic_${syntheticCounter}`;
    return {
      artifactId: id,
      path: `/synthetic/${id}`,
      sha256: "0".repeat(64),
      byteLength,
      lineCount,
      content: "",
      sourceMap: [],
    };
  }

  /** Synthetic record with exactly the requested estimated weight (must be even and >= 32768). */
  function syntheticWithWeight(weight: number): ArtifactRecord {
    return synthetic((weight - 32768) / 2);
  }

  /** A single oversized record stays alone, so every older entry is evicted. */
  function flushDefaultStore(): void {
    defaultArtifactStore.put(syntheticWithWeight(DEFAULT_STORE_MAX_ESTIMATED_BYTES + 2));
  }

  const HUNDRED_MB = 100_000_000;

  it("evicts the least recently used entry when nothing refreshed it", () => {
    flushDefaultStore();
    const a = syntheticWithWeight(HUNDRED_MB);
    const b = syntheticWithWeight(HUNDRED_MB);
    const c = syntheticWithWeight(HUNDRED_MB);
    defaultArtifactStore.put(a);
    defaultArtifactStore.put(b);
    defaultArtifactStore.put(c);
    expect(defaultArtifactStore.get(a.artifactId)).toBeUndefined();
    expect(defaultArtifactStore.get(b.artifactId)).toBe(b);
    expect(defaultArtifactStore.get(c.artifactId)).toBe(c);
  });

  it("treats a public get as a recency refresh", () => {
    flushDefaultStore();
    const a = syntheticWithWeight(HUNDRED_MB);
    const b = syntheticWithWeight(HUNDRED_MB);
    const c = syntheticWithWeight(HUNDRED_MB);
    defaultArtifactStore.put(a);
    defaultArtifactStore.put(b);
    defaultArtifactStore.get(a.artifactId);
    defaultArtifactStore.put(c);
    expect(defaultArtifactStore.get(b.artifactId)).toBeUndefined();
    expect(defaultArtifactStore.get(a.artifactId)).toBe(a);
    expect(defaultArtifactStore.get(c.artifactId)).toBe(c);
  });

  it("treats a session query lookup as a recency refresh", async () => {
    flushDefaultStore();
    const a = syntheticWithWeight(HUNDRED_MB);
    const b = syntheticWithWeight(HUNDRED_MB);
    const c = syntheticWithWeight(HUNDRED_MB);
    defaultArtifactStore.put(a);
    defaultArtifactStore.put(b);
    await sessionTextArtifacts.query({ artifactId: a.artifactId, query: "x", maxTokens: 10 });
    defaultArtifactStore.put(c);
    expect(defaultArtifactStore.get(b.artifactId)).toBeUndefined();
    expect(defaultArtifactStore.get(a.artifactId)).toBe(a);
    expect(defaultArtifactStore.get(c.artifactId)).toBe(c);
  });

  it("treats a session summarize lookup as a recency refresh", async () => {
    flushDefaultStore();
    const a = syntheticWithWeight(HUNDRED_MB);
    const b = syntheticWithWeight(HUNDRED_MB);
    const c = syntheticWithWeight(HUNDRED_MB);
    defaultArtifactStore.put(a);
    defaultArtifactStore.put(b);
    await sessionTextArtifacts.summarize({ artifactId: a.artifactId, maxTokens: 10 });
    defaultArtifactStore.put(c);
    expect(defaultArtifactStore.get(b.artifactId)).toBeUndefined();
    expect(defaultArtifactStore.get(a.artifactId)).toBe(a);
    expect(defaultArtifactStore.get(c.artifactId)).toBe(c);
  });

  it("weighs a session-indexed record like a regular record (exact boundary)", async () => {
    const path = writeFixture("one\n".repeat(16_384) + "three needle\n");
    flushDefaultStore();
    const meta = await indexSession(path);
    const weight = weightOf(meta);

    // Total exactly at the bound keeps both entries.
    const fits = syntheticWithWeight(DEFAULT_STORE_MAX_ESTIMATED_BYTES - weight);
    defaultArtifactStore.put(fits);
    expect(defaultArtifactStore.get(meta.artifactId)).toBeDefined();
    expect(defaultArtifactStore.get(fits.artifactId)).toBe(fits);

    // Two bytes over the bound evicts the older session record.
    flushDefaultStore();
    await indexSession(path);
    const over = syntheticWithWeight(DEFAULT_STORE_MAX_ESTIMATED_BYTES - weight + 2);
    defaultArtifactStore.put(over);
    expect(defaultArtifactStore.get(meta.artifactId)).toBeUndefined();
    expect(defaultArtifactStore.get(over.artifactId)).toBe(over);
  });

  it("evicts session-indexed ids so later queries read them as missing", async () => {
    const path = writeFixture("evict needle\n");
    const meta = await indexSession(path);
    flushDefaultStore();
    await expect(
      Promise.resolve().then(() => sessionTextArtifacts.query({ artifactId: meta.artifactId, query: "evict", maxTokens: 100 })),
    ).rejects.toThrow(/Artifact not indexed/);
    // Reindexing restores it.
    await indexSession(path);
    const result = await sessionTextArtifacts.query({ artifactId: meta.artifactId, query: "evict", maxTokens: 100 });
    expect(result.excerpts).toHaveLength(1);
  });
});
