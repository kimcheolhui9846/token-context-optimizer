import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import sharp from "sharp";

const exec = promisify(execFile);
const runner = fileURLToPath(new URL("../tools/b6-product-replay.mjs", import.meta.url));
const repo = fileURLToPath(new URL("../../", import.meta.url));
const bundleCommit = "976c403d30650b1aee1e16aa9db297d2ccfdc9ea";
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const full = { left: 0, top: 0, width: 600, height: 300 };
const band = { left: 11, top: 17, width: 88, height: 49 };

async function fixture(t) {
  const dir = await mkdtemp(join(tmpdir(), "B6 product replay "));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const root = join(dir, "source archive");
  await mkdir(join(root, "variants"), { recursive: true });
  const source = sharp({ create: { width: 600, height: 300, channels: 3, background: "#4fa562" } });
  const png = await source.clone().png().toBuffer();
  const jpeg = await source.clone().jpeg({ quality: 50, chromaSubsampling: "4:2:0" }).toBuffer();
  await writeFile(join(root, "variants", "clean.png"), png);
  await writeFile(join(root, "variants", "stress.jpg"), jpeg);
  const { stdout: bundleBytes } = await exec("git", ["show", bundleCommit + ":bin/token-context-optimizer.mjs"], {
    cwd: repo, encoding: "buffer", maxBuffer: 8 * 1024 * 1024, windowsHide: true,
  });
  assert.equal(sha(bundleBytes), "0623ed89223f7abe671e3fc0395ffb4bd9faccc5d9715e84ed094c8aa8a64c8e");
  const bundle = join(dir, "pinned bundle.mjs");
  await writeFile(bundle, bundleBytes);
  const rows = ["F", "C"].flatMap((prefix) => Array.from({ length: 18 }, (_, i) => ({
    id: prefix + String(i + 1).padStart(2, "0"),
    family: "fixture",
    question: "q" + (i + 1),
    condition: prefix === "F" ? "clean" : "stress",
    sourceFile: prefix === "F" ? "variants/clean.png" : "variants/stress.jpg",
    sourceSha256: sha(prefix === "F" ? png : jpeg),
    sourceWidth: 600,
    sourceHeight: 300,
    region: i === 1 ? null : i === 2 ? full : band,
  })));
  const plan = join(dir, "freeze.json");
  return { dir, root, bundle, bundleBytes, plan, rows, png, jpeg };
}

async function freeze(f, rows = f.rows, bundleBytes = f.bundleBytes) {
  const bytes = Buffer.from(JSON.stringify({ bundleSha256: sha(bundleBytes), rows }) + "\r\n");
  await writeFile(f.plan, bytes);
  return sha(bytes);
}

async function run(f, out, digest, extra = []) {
  const args = [runner, "--plan", f.plan, "--freeze-sha", digest, "--source-root", f.root,
    "--bundle", f.bundle, "--out", out, ...extra];
  try {
    const result = await exec(process.execPath, args, { timeout: 60_000, windowsHide: true });
    return { code: 0, stderr: result.stderr };
  } catch (error) {
    if (!Number.isInteger(error.code)) throw error;
    return { code: error.code, stderr: error.stderr };
  }
}

const loadRows = async (out) => (await readFile(join(out, "views.jsonl"), "utf8")).trimEnd().split("\n").map((line) => JSON.parse(line));
const loadReceipt = async (out) => JSON.parse(await readFile(join(out, "receipt.json"), "utf8"));

test("replays real PNG and JPEG originals, overview bytes and exact regions across fresh servers", async (t) => {
  const f = await fixture(t);
  const digest = await freeze(f);
  const out = join(f.dir, "replay one");
  const rerun = join(f.dir, "replay two");
  for (const dir of [out, rerun]) assert.deepEqual(await run(f, dir, digest), { code: 0, stderr: "" });
  for (const name of ["views.jsonl", "receipt.json"]) {
    const first = await readFile(join(out, name), "utf8");
    assert.equal(first, await readFile(join(rerun, name), "utf8"));
    assert.doesNotMatch(first, /source archive|variants[/\\]|[A-Za-z]:\\|base64/);
  }
  const rows = await loadRows(out);
  assert.deepEqual(rows.map(({ id }) => id), f.rows.map(({ id }) => id));
  assert.equal((await loadReceipt(out)).freezeSha256, digest);
  assert.equal((await loadReceipt(out)).counts.toolCalls, 144);
  for (const [i, { views }] of rows.entries()) {
    const expectedOriginal = i < 18 ? f.png : f.jpeg;
    assert.deepEqual(Object.keys(views), ["original", "overview", "region"]);
    for (const view of Object.values(views)) {
      assert.equal(view.status, "ok");
      assert.match(view.file, /^images\/[FC]\d{2}-(original|overview|region)\.(png|jpg)$/);
      const bytes = await readFile(join(out, view.file));
      assert.equal(sha(bytes), view.sha256);
      assert.deepEqual(bytes, await readFile(join(rerun, view.file)));
      const { info } = await sharp(bytes).raw().toBuffer({ resolveWithObject: true });
      assert.deepEqual([info.width, info.height], [view.width, view.height]);
      if (view.kind === "original") assert.deepEqual(bytes, expectedOriginal);
      else assert.equal((await sharp(bytes).metadata()).format, "jpeg");
    }
    assert.equal(views.original.kind, "original");
    assert.equal(views.overview.kind, "jpeg");
    assert.deepEqual([views.overview.width, views.overview.height], [512, 256]);
    assert.deepEqual(views.region.region, f.rows[i].region ?? full);
    assert.equal(views.region.kind, i % 18 === 1 || i % 18 === 2 ? "original" : "jpeg");
  }
});

test("bad source digest and out-of-bounds band fail with all rows and extra views preserved", async (t) => {
  const f = await fixture(t);
  f.rows[0].sourceSha256 = "0".repeat(64);
  f.rows[1].region = { left: 599, top: 0, width: 2, height: 1 };
  const out = join(f.dir, "errors");
  const result = await run(f, out, await freeze(f));
  assert.equal(result.code, 1, result.stderr);
  const rows = await loadRows(out);
  assert.equal(rows.length, 36);
  for (const view of Object.values(rows[0].views)) {
    assert.equal(view.status, "error");
    assert.equal(view.code, "source_sha_mismatch");
    assert.equal(view.file, null);
  }
  assert.equal(rows[1].views.region.code, "region_out_of_bounds");
  assert.equal(rows[1].views.original.status, "ok");
  assert.equal(rows[1].views.overview.status, "ok");
  assert.equal(rows[35].views.region.status, "ok");
  assert.equal((await loadReceipt(out)).counts.toolCalls, 139);
});

test("rejects mismatched freeze and bundle bytes, duplicate IDs and nonempty output", async (t) => {
  const f = await fixture(t);
  const digest = await freeze(f);
  const out = join(f.dir, "rejected");
  assert.match((await run(f, out, "0".repeat(64))).stderr, /freeze_sha_mismatch/);
  await writeFile(f.bundle, Buffer.concat([f.bundleBytes, Buffer.from("\n")]));
  assert.match((await run(f, out, digest)).stderr, /bundle_sha_mismatch/);
  await writeFile(f.bundle, f.bundleBytes);
  await mkdir(out);
  const keep = join(out, "keep.txt");
  await writeFile(keep, "existing content");
  assert.match((await run(f, out, digest)).stderr, /output_not_empty/);
  assert.equal(await readFile(keep, "utf8"), "existing content");
  f.rows[1].id = f.rows[0].id;
  assert.match((await run(f, join(f.dir, "duplicate"), await freeze(f))).stderr, /invalid_plan_ids/);
});

test("rejects false original references, incorrect crop echoes and JPEGs that fail decoding", async (t) => {
  const f = await fixture(t);
  const outside = join(f.dir, "outside.png");
  await writeFile(outside, f.png);
  const product = join(f.dir, "real-product.mjs");
  await writeFile(product, f.bundleBytes);
  // Change individual wire responses while keeping the actual product and JSON-RPC client.
  const proxy = [
    'import { spawn } from "node:child_process";',
    'import { createInterface } from "node:readline";',
    'import { createHash } from "node:crypto";',
    'const peer = spawn(process.execPath, [' + JSON.stringify(product) + '], { windowsHide: true });',
    'process.stdin.pipe(peer.stdin);',
    'for await (const line of createInterface({ input: peer.stdout })) {',
    '  const r = JSON.parse(line);',
    '  const s = r.result?.structuredContent;',
    '  if (r.id === 3) s.source.path = ' + JSON.stringify(outside) + ';',
    '  if (r.id === 4) {',
    '    const image = r.result.content.find(({ type }) => type === "image");',
    '    const bytes = Buffer.from(image.data, "base64").subarray(0, -2);',
    '    image.data = bytes.toString("base64");',
    '    s.output.byteLength = bytes.length;',
    '    s.output.sha256 = createHash("sha256").update(bytes).digest("hex");',
    '  }',
    '  if (r.id === 5) s.region.x += 1;',
    '  if (r.id === 7) { delete r.result; r.error = { code: -32602, message: "private detail" }; }',
    '  console.log(JSON.stringify(r));',
    '}',
  ].join("\n");
  await writeFile(f.bundle, proxy);
  const out = join(f.dir, "invalid echoes");
  const result = await run(f, out, await freeze(f, f.rows, proxy));
  assert.equal(result.code, 1, result.stderr);
  const rows = await loadRows(out);
  assert.equal(rows.length, 36);
  assert.deepEqual(Object.values(rows[0].views).map(({ code, file }) => [code, file]), [
    ["ref_outside_root", null], ["jpeg_decode_failed", null], ["crop_region_mismatch", null],
  ]);
  assert.equal(rows[1].views.original.code, "rpc_-32602");
  assert.equal(rows[1].views.region.status, "ok");
  assert.doesNotMatch(await readFile(join(out, "views.jsonl"), "utf8"), /outside\.png|private detail/);
});
