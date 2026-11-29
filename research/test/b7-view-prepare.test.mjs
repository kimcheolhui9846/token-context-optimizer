import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import sharp from "sharp";
import { minimalEnv } from "../src/mcp-view-comparison-client.mjs";

const preparer = new URL("../tools/b7-view-prepare.mjs", import.meta.url);
const selector = new URL("../src/selector.mjs", import.meta.url);
const localBundle = fileURLToPath(new URL("../../bin/token-context-optimizer.mjs", import.meta.url));
const total = "What is the total number of units?";
const maximum = "Which site has the maximum units?";
const lookup = "How many units are listed for CEDAR?";
const full = { left: 0, top: 0, width: 960, height: 880 };
const partial = { left: 10, top: 20, width: 320, height: 140 };
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const readText = (dir, file) => readFile(join(dir, file), "utf8");

async function fixture(t, realOcr = false) {
  const dir = await mkdtemp(join(tmpdir(), "b7-view-test-"));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const sourceRoot = join(dir, "pages");
  const langDir = realOcr ? process.env.B7_TEST_LANG_DIR : join(dir, "lang");
  await mkdir(join(sourceRoot, "images"), { recursive: true });
  if (!realOcr) {
    await mkdir(langDir);
    await writeFile(join(langDir, "eng.traineddata"), "artificial, OCR is injected");
  }
  const pagePath = join(sourceRoot, "images", "p01.png");
  const canvas = sharp({
    create: { width: full.width, height: full.height, channels: 3, background: "#ffffff" },
  });
  if (realOcr) {
    const text = ["CEDAR 123 UNITS", "PINE 240 UNITS", "TOTAL UNITS 363"]
      .map((row, i) => '<text x="100" y="' + (114 + i * 225) + '">' + row + "</text>").join("");
    const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="880">' +
      '<g font-family="Arial" font-size="42" fill="black">' + text + "</g></svg>";
    canvas.composite([{ input: Buffer.from(svg) }]);
  }
  const source = await canvas.removeAlpha().png().toBuffer();
  await writeFile(pagePath, source);
  const manifest = join(dir, "manifest.json");
  const bundle = process.env.B7_TEST_BUNDLE ?? localBundle;
  const pins = {
    bundleSha256: sha(await readFile(bundle)),
    langSha256: sha(await readFile(join(langDir, "eng.traineddata"))),
    selectorSha256: sha((await readFile(selector, "utf8")).replace(/\r\n/g, "\n")),
  };
  const spec = { schema: 1, pins, pages: [{
    id: "p01", file: "images/p01.png", sha256: sha(source), width: 960, height: 880,
    questions: [{ id: "q002", text: total }, { id: "q001", text: lookup }],
  }] };
  const freeze = async () => {
    const bytes = Buffer.from(JSON.stringify(spec) + "\r\n");
    await writeFile(manifest, bytes);
    return sha(bytes);
  };
  const args = { manifest, freezeSha: await freeze(), sourceRoot, bundle, langDir, out: join(dir, "out") };
  return { args, dir, spec, freeze, pagePath, source };
}

async function injected(f, { selection, mutate } = {}) {
  const jpeg = await sharp(f.source).extract(partial).jpeg().toBuffer();
  const source = {
    artifactId: "synthetic-artifact", path: f.pagePath, sha256: sha(f.source), byteLength: f.source.length,
    width: full.width, height: full.height, channels: 3, bitDepth: 8, format: "png",
    mimeType: "image/png", validationProfile: "png-rgb8-tolerant-v1", alpha: "none", ignoredChunks: [],
  };
  const events = [];
  const lines = [{
    text: "selection only", confidence: 99, box: [10, 20, 40, 18],
    words: [{ text: "selection", box: [10, 20, 25, 18] }],
  }];
  const adapters = {
    expectedPages: 1,
    langSha256: f.spec.pins.langSha256,
    startServer: async () => ({
      initOk: true,
      async callTool(tool, args) {
        events.push([tool, args]);
        if (tool === "index_image_artifact") return { ok: true, structured: source, image: null };
        const region = args.region;
        const fullFrame = region.width === full.width && region.height === full.height;
        const structured = {
          status: fullFrame ? "original" : "cropped", fullFrame, source: { ...source }, region: { ...region },
        };
        const response = { ok: true, structured, image: null };
        if (!fullFrame) {
          structured.output = {
            sha256: sha(jpeg), byteLength: jpeg.length, width: partial.width, height: partial.height,
            format: "jpeg", mimeType: "image/jpeg", quality: 75, encoder: { name: "jpeg-js", version: "0.4.4" },
            validation: { format: "jpeg", mimeType: "image/jpeg", channels: 3, width: partial.width,
              height: partial.height, validationProfile: "jpeg-ycbcr8-baseline-444-v1" },
          };
          response.image = { data: jpeg.toString("base64"), mimeType: "image/jpeg" };
        }
        mutate?.(response, args);
        return response;
      },
      async close() { events.push(["close"]); return { code: 0, signal: null }; },
    }),
    selectWindow(actual, question) {
      assert.deepEqual(actual, lines);
      events.push(["select", question]);
      return selection?.(question) ?? { matched: true, band: partial };
    },
    async ocr(bytes) {
      assert.deepEqual(bytes, f.source);
      events.push(["ocr"]);
      return lines;
    },
  };
  return { adapters, events, jpeg };
}

async function receipts(path) {
  return {
    rows: (await readText(path, "views.jsonl")).trimEnd().split("\n").map(JSON.parse),
    receipt: JSON.parse(await readText(path, "receipt.json")),
  };
}

test("indexes and reads each original once, saves exact returned bytes and labels retries", async (t) => {
  const { prepareViews } = await import(preparer);
  const f = await fixture(t);
  const { adapters, events, jpeg } = await injected(f);
  await prepareViews(f.args, adapters);
  const { rows, receipt } = await receipts(f.args.out);
  assert.deepEqual(events.map(([event]) => event), [
    "index_image_artifact", "crop_image_artifact", "ocr", "select", "crop_image_artifact",
    "select", "crop_image_artifact", "close",
  ]);
  assert.equal(events[0][1].profile, "tolerant");
  assert.deepEqual(events[1][1].region, { x: 0, y: 0, width: 960, height: 880 });
  assert.deepEqual(rows.map(({ id, pageId, question, sourceSha256, retry }) =>
    [id, pageId, question, sourceSha256, retry]), [
    ["q002", "p01", total, sha(f.source), true], ["q001", "p01", lookup, sha(f.source), false],
  ]);
  assert.deepEqual(rows[0].original, rows[1].original);
  assert.equal((await readdir(join(f.args.out, "images"))).length, 3);
  for (const row of rows) {
    const { file: originalFile, ...original } = row.original;
    const { file: firstFile, ...first } = row.first;
    assert.match(originalFile, /^images\/[^/]+\.png$/);
    assert.match(firstFile, /^images\/[^/]+\.jpg$/);
    assert.deepEqual(original, { kind: "original", sha256: sha(f.source), width: 960, height: 880,
      region: full, mime: "image/png" });
    assert.deepEqual(first, { kind: "crop", sha256: sha(jpeg), width: 320, height: 140,
      region: partial, mime: "image/jpeg" });
    assert.deepEqual(await readFile(join(f.args.out, originalFile)), f.source);
    assert.deepEqual(await readFile(join(f.args.out, firstFile)), jpeg);
  }
  assert.deepEqual(receipt.counts, { pages: 1, questions: 2, indexCalls: 1, selectorReads: 1,
    originalCalls: 1, cropCalls: 2, retries: 1 });
  assert.deepEqual(receipt.pins, f.spec.pins);
  assert.equal(receipt.manifestSha256, f.args.freezeSha);
  const second = join(f.dir, "second");
  await prepareViews({ ...f.args, out: second }, (await injected(f)).adapters);
  assert.equal(await readText(second, "receipt.json"), await readText(f.args.out, "receipt.json"));
  assert.equal(await readText(second, "views.jsonl"), await readText(f.args.out, "views.jsonl"));
  await assert.rejects(prepareViews(f.args, adapters), /output_unavailable/);
});

test("unmatched and fully matched windows share the same real full reference", async (t) => {
  const { prepareViews } = await import(preparer);
  const f = await fixture(t);
  const { adapters, events } = await injected(f, {
    selection: (question) => question === total ? { matched: false } : { matched: true, band: full },
  });
  await prepareViews(f.args, adapters);
  const { rows, receipt } = await receipts(f.args.out);
  for (const row of rows) {
    assert.deepEqual(row.first, row.original);
    assert.equal(row.retry, false);
  }
  assert.equal(events.filter(([event]) => event === "crop_image_artifact").length, 1);
  assert.equal(receipt.counts.cropCalls, 0);
});

test("rejects changed frozen inputs before indexing", async (t) => {
  const { prepareViews } = await import(preparer);
  for (const [name, modify] of [
    ["freeze_sha_mismatch", (f) => { f.args.freezeSha = "0".repeat(64); }],
    ["bundle_sha_mismatch", (f) => { f.spec.pins.bundleSha256 = "0".repeat(64); }],
    ["selector_sha_mismatch", (f) => { f.spec.pins.selectorSha256 = "0".repeat(64); }],
    ["lang_sha_mismatch", (f) => { f.spec.pins.langSha256 = "0".repeat(64); }],
    ["source_sha_mismatch", (f) => { f.spec.pages[0].sha256 = "0".repeat(64); }],
    ["invalid_page", (f) => { f.spec.pages[0].file = "../p01.png"; }],
    ["invalid_question", (f) => { f.spec.pages[0].questions[1].id = "q002"; }],
  ]) {
    await t.test(name, async (sub) => {
      const f = await fixture(sub);
      const { adapters, events } = await injected(f);
      modify(f);
      if (name !== "freeze_sha_mismatch") f.args.freezeSha = await f.freeze();
      await assert.rejects(prepareViews(f.args, adapters), new RegExp(name));
      assert.ok(!events.some(([event]) => event === "index_image_artifact"));
    });
  }
});

test("rejects unexpected returned geometry, bytes, and original reference provenance", async (t) => {
  const { prepareViews } = await import(preparer);
  for (const [name, tamper] of [
    ["crop_region_mismatch", (r) => { if (r.image) r.structured.region.x++; }],
    ["jpeg_sha_mismatch", (r) => { if (r.image) r.structured.output.sha256 = "0".repeat(64); }],
    ["jpeg_decode_failed", (r) => {
      if (!r.image) return;
      const data = Buffer.from("not a JPEG");
      r.image.data = data.toString("base64");
      Object.assign(r.structured.output, { sha256: sha(data), byteLength: data.length });
    }],
    ["jpeg_dims_mismatch", (r) => { if (r.image) r.structured.output.width++; }],
    ["source_identity_mismatch", (r) => { if (!r.image) r.structured.source.artifactId = "another"; }],
    ["ref_outside_root", (r) => { if (!r.image) r.structured.source.path = join(tmpdir(), "unrelated.png"); }],
    ["original_payload_invalid", (r) => { if (!r.image) r.structured.output = null; }],
    ["unexpected_error", () => { throw new Error("private path D:/example/hidden"); }],
  ]) {
    await t.test(name, async (sub) => {
      const f = await fixture(sub);
      const { adapters, events } = await injected(f, { mutate: tamper });
      await assert.rejects(prepareViews(f.args, adapters), new RegExp(name));
      const receipt = await readText(f.args.out, "receipt.json");
      assert.equal(JSON.parse(receipt).failure.code, name);
      assert.ok(!receipt.includes("hidden"));
      assert.equal(events.at(-1)[0], "close");
    });
  }
});

function cli({ manifest, freezeSha, sourceRoot, bundle, langDir, out }) {
  return spawnSync(process.execPath, [fileURLToPath(preparer), "--manifest", manifest, "--freeze-sha", freezeSha,
    "--source-root", sourceRoot, "--bundle", bundle, "--lang-dir", langDir, "--out", out], {
    encoding: "utf8", env: minimalEnv(), timeout: 50_000, windowsHide: true,
  });
}

test("rejects a compact manifest through the CLI", async (t) => {
  const f = await fixture(t);
  const result = cli(f.args);
  assert.equal(result.status, 1);
  assert.match(result.stderr, /invalid_manifest_size/);
});

test("prepares a 24-page artificial corpus through the CLI using genuine MCP and local Tesseract", {
  skip: !process.env.B7_TEST_LANG_DIR && "set B7_TEST_LANG_DIR to a local directory with pinned English traineddata",
}, async (t) => {
  const f = await fixture(t, true);
  for (let n = 2; n <= 24; n++) {
    const id = "p" + String(n).padStart(2, "0");
    const file = "images/" + id + ".png";
    const marker = Buffer.from([n, 0, 0]);
    const bytes = await sharp(f.source).composite([{
      input: marker, raw: { width: 1, height: 1, channels: 3 }, left: 959, top: 879,
    }]).removeAlpha().png().toBuffer();
    await writeFile(join(f.args.sourceRoot, file), bytes);
    const qid = (number) => "q" + String(number).padStart(3, "0");
    f.spec.pages.push({ id, file, sha256: sha(bytes), width: full.width, height: full.height,
      questions: [{ id: qid(n * 2 - 1), text: n % 2 ? total : maximum }, { id: qid(n * 2), text: lookup }] });
  }
  f.args.freezeSha = await f.freeze();
  const result = cli(f.args);
  assert.equal(result.status, 0, result.error?.message ?? result.stderr);
  const { rows, receipt } = await receipts(f.args.out);
  assert.equal(rows.length, 48);
  assert.deepEqual(rows.map(({ question }) => question), f.spec.pages.flatMap(({ questions }) =>
    questions.map(({ text }) => text)));
  for (const row of rows) {
    assert.equal(row.first.kind, "crop");
    assert.equal(row.retry, row.question === total || row.question === maximum);
    const original = await readFile(join(f.args.out, row.original.file));
    const source = f.spec.pages.find(({ id }) => id === row.pageId);
    assert.deepEqual(original, await readFile(join(f.args.sourceRoot, source.file)));
    const crop = await readFile(join(f.args.out, row.first.file));
    assert.equal(sha(crop), row.first.sha256);
    assert.equal((await sharp(crop).metadata()).format, "jpeg");
  }
  assert.deepEqual(receipt.counts, { pages: 24, questions: 48, indexCalls: 24, selectorReads: 24,
    originalCalls: 24, cropCalls: 48, retries: 24 });
});
