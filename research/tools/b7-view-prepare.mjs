import { createHash } from "node:crypto";
import { appendFile, lstat, mkdir, readFile, realpath, stat, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import sharp from "sharp";
import { createWorker } from "tesseract.js";
import { minimalEnv, startServer } from "../src/mcp-view-comparison-client.mjs";
import { selectWindow } from "../src/selector.mjs";

const LANG_SHA = "5dc5d8d640a212c9d6184921ba103b186f50e0fed9ee716c53e6b312b400d747";
const TESSERACT_VERSION = createRequire(import.meta.url)("tesseract.js/package.json").version;
const FULL = { left: 0, top: 0, width: 960, height: 880 };
const PIN_NAMES = ["bundleSha256", "langSha256", "selectorSha256"];
const SELECTOR_FILE = new URL("../src/selector.mjs", import.meta.url);
const LOOKUP = /^How many units are listed for (?:CEDAR|MAPLE|BIRCH|ASPEN|ELM|PINE)\?$/;
const BROAD = new Set(["What is the total number of units?", "Which site has the maximum units?"]);
const RETRY = /\b(?:total|maximum)\b/i;
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const isDigest = (value) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);

class PreparationError extends Error {}

function ensure(condition, code) {
  if (!condition) throw new PreparationError(code);
}

function codeFor(error) {
  return error instanceof PreparationError ? error.message : "unexpected_error";
}

function inside(root, path) {
  const rel = relative(root, path);
  return rel !== ".." && !rel.startsWith(".." + sep) && !isAbsolute(rel);
}

async function regularFile(path, code) {
  ensure((await lstat(path).catch(() => null))?.isFile(), code);
  const bytes = await readFile(path).catch(() => null);
  ensure(bytes, code);
  return bytes;
}

function validateManifest(manifest, expectedPages) {
  ensure(manifest?.schema === 1, "invalid_manifest_schema");
  ensure(Array.isArray(manifest.pages) && manifest.pages.length === expectedPages, "invalid_manifest_size");
  ensure(PIN_NAMES.every((name) => isDigest(manifest.pins?.[name])), "invalid_manifest_pins");
  const seenPages = new Set();
  const seenDigests = new Set();
  const seenQuestions = new Set();
  for (const page of manifest.pages) {
    ensure(typeof page?.id === "string" && /^p(?:0[1-9]|1[0-9]|2[0-4])$/.test(page.id) &&
      !seenPages.has(page.id) && page.file === "images/" + page.id + ".png" &&
      isDigest(page.sha256) && !seenDigests.has(page.sha256) &&
      page.width === FULL.width && page.height === FULL.height, "invalid_page");
    seenPages.add(page.id);
    seenDigests.add(page.sha256);
    ensure(Array.isArray(page.questions) && page.questions.length === 2, "invalid_page_questions");
    for (const q of page.questions) {
      ensure(typeof q?.id === "string" && /^q0(?:0[1-9]|[1-3][0-9]|4[0-8])$/.test(q.id) &&
        !seenQuestions.has(q.id) && typeof q.text === "string" &&
        (BROAD.has(q.text) || LOOKUP.test(q.text)), "invalid_question");
      seenQuestions.add(q.id);
    }
    ensure(page.questions.filter(({ text }) => BROAD.has(text)).length === 1, "invalid_page_questions");
  }
  return Object.fromEntries(PIN_NAMES.map((name) => [name, manifest.pins[name]]));
}

async function authorizeOutput(path, root) {
  const target = resolve(path);
  const parent = await realpath(dirname(target)).catch(() => null);
  ensure(parent, "output_unavailable");
  const out = resolve(parent, relative(dirname(target), target));
  ensure(!inside(root, out), "output_inside_source_root");
  ensure(await mkdir(out).then(() => true, () => false), "output_unavailable");
  return out;
}

async function verifySourceFile(page, root) {
  const path = await realpath(join(root, page.file)).catch(() => null);
  ensure(path, "source_unreadable");
  ensure(inside(root, path), "source_outside_root");
  const bytes = await regularFile(path, "source_unreadable");
  ensure(sha(bytes) === page.sha256, "source_sha_mismatch");
  const meta = await sharp(bytes, { failOn: "warning" }).metadata().catch(() => null);
  ensure(meta?.format === "png" && meta.channels === 3 && meta.depth === "uchar", "source_format_invalid");
  ensure(meta.width === page.width && meta.height === page.height, "source_dims_mismatch");
  return { path, sha256: page.sha256, width: page.width, height: page.height, byteLength: bytes.length };
}

async function verifySourceEcho(echo, source, root) {
  ensure(echo?.sha256 === source.sha256, "source_sha_mismatch");
  ensure(echo.width === source.width && echo.height === source.height, "source_dims_mismatch");
  ensure(echo.byteLength === source.byteLength && echo.format === "png" && echo.mimeType === "image/png" &&
    echo.channels === 3 && echo.bitDepth === 8 && echo.validationProfile === "png-rgb8-tolerant-v1" &&
    echo.alpha === "none" && Array.isArray(echo.ignoredChunks), "source_provenance_mismatch");
  ensure(typeof echo.artifactId === "string" && echo.artifactId.length > 0 &&
    (!source.artifactId || echo.artifactId === source.artifactId), "source_identity_mismatch");
  ensure(typeof echo.path === "string" && isAbsolute(echo.path) && inside(root, echo.path), "ref_outside_root");
  const path = await realpath(echo.path).catch(() => null);
  ensure(path, "ref_unreadable");
  ensure(inside(root, path), "ref_outside_root");
  ensure(relative(source.path, path) === "", "source_path_mismatch");
  return path;
}

function validateBand(band) {
  const { left, top, width, height } = band ?? {};
  ensure([left, top, width, height].every(Number.isSafeInteger) && left >= 0 && top >= 0 &&
    width > 0 && height > 0 && left <= FULL.width - width && top <= FULL.height - height, "invalid_region");
  return { left, top, width, height };
}

async function verifyJpeg(image, output, region) {
  ensure(image?.mimeType === "image/jpeg" && typeof image.data === "string", "jpeg_payload_invalid");
  const bytes = Buffer.from(image.data, "base64");
  ensure(bytes.length && bytes.toString("base64") === image.data, "jpeg_payload_invalid");
  const digest = sha(bytes);
  ensure(output?.sha256 === digest, "jpeg_sha_mismatch");
  ensure(output.byteLength === bytes.length && output.mimeType === "image/jpeg" && output.format === "jpeg" &&
    output.quality === 75 && output.encoder?.name === "jpeg-js" && output.encoder.version === "0.4.4" &&
    output.validation?.validationProfile === "jpeg-ycbcr8-baseline-444-v1" &&
    output.validation.channels === 3 && output.validation.format === "jpeg" &&
    output.validation.mimeType === "image/jpeg", "jpeg_provenance_mismatch");
  const decoded = await (async () => {
    const pipeline = sharp(bytes, { failOn: "warning" });
    if ((await pipeline.metadata()).format !== "jpeg") return null;
    return (await pipeline.raw().toBuffer({ resolveWithObject: true })).info;
  })().catch(() => null);
  ensure(decoded?.channels === 3, "jpeg_decode_failed");
  ensure([output, output.validation, decoded].every(({ width, height }) =>
    width === region.width && height === region.height), "jpeg_dims_mismatch");
  return bytes;
}

async function getView(call, source, root, region, fullFrame) {
  const { left: x, top: y, width, height } = region;
  const { structured, image } = await call("crop_image_artifact", {
    artifactId: source.artifactId, region: { x, y, width, height },
  });
  const path = await verifySourceEcho(structured?.source, source, root);
  const actual = structured.region;
  ensure(actual && Object.keys(actual).length === 4 && actual.x === x && actual.y === y &&
    actual.width === width && actual.height === height, "crop_region_mismatch");
  ensure(structured.fullFrame === fullFrame && structured.status === (fullFrame ? "original" : "cropped"),
    "crop_kind_mismatch");
  if (!fullFrame) return verifyJpeg(image, structured.output, region);
  ensure(!image && !Object.hasOwn(structured, "output"), "original_payload_invalid");
  const bytes = await regularFile(path, "ref_unreadable");
  ensure(bytes.length === source.byteLength && sha(bytes) === source.sha256, "ref_sha_mismatch");
  return bytes;
}

async function localOcr(bytes, langPath) {
  ensure(TESSERACT_VERSION === "5.1.1", "tesseract_version_mismatch");
  let rejectWorker;
  const workerFailure = new Promise((_, reject) => { rejectWorker = reject; });
  // The explicit absolute path and disabled cache limit language loading to the verified local file.
  const worker = await Promise.race([
    createWorker("eng", 1, {
      langPath, gzip: false, cacheMethod: "none",
      errorHandler: () => rejectWorker(new PreparationError("ocr_worker_failed")),
    }),
    workerFailure,
  ]);
  try {
    const { data } = await Promise.race([worker.recognize(bytes, {}, { blocks: true }), workerFailure]);
    ensure(Array.isArray(data.blocks), "ocr_geometry_invalid");
    const box = ({ x0, y0, x1, y1 }) => [x0, y0, x1 - x0, y1 - y0];
    return data.blocks.flatMap(({ paragraphs }) => paragraphs.flatMap(({ lines }) => lines.map((line) => ({
      text: line.text.trim(), confidence: line.confidence, box: box(line.bbox),
      words: line.words.map((word) => ({ text: word.text, box: box(word.bbox) })),
    }))));
  } finally {
    await worker.terminate();
  }
}

async function saveView(out, file, region, bytes, kind) {
  await writeFile(join(out, file), bytes, { flag: "wx" });
  return { kind, file, sha256: sha(bytes), width: region.width, height: region.height, region,
    mime: kind === "original" ? "image/png" : "image/jpeg" };
}

// Adapters are for compact synthetic tests. The CLI always uses the pinned language, real MCP and selector.
export async function prepareViews(args, {
  expectedPages = 24, langSha256 = LANG_SHA, startServer: start = startServer,
  ocr = localOcr, selectWindow: select = selectWindow,
} = {}) {
  const root = await realpath(args.sourceRoot).catch(() => null);
  ensure(root && (await stat(root)).isDirectory() && !root.includes(";") && root.trim() === root,
    "invalid_source_root");
  const out = await authorizeOutput(args.out, root);
  const counts = { pages: 0, questions: 0, indexCalls: 0, selectorReads: 0, originalCalls: 0, cropCalls: 0, retries: 0 };
  const receipt = { manifestSha256: null, pins: null, counts, runtime: {
    node: process.version, sharp: sharp.versions.sharp, vips: sharp.versions.vips, tesseract: TESSERACT_VERSION,
  } };
  const roster = join(out, "views.jsonl");
  let stage = "inputs";
  let pageId;
  let questionId;
  let client;
  try {
    const manifestBytes = await regularFile(await realpath(args.manifest), "manifest_unreadable");
    receipt.manifestSha256 = sha(manifestBytes);
    ensure(receipt.manifestSha256 === args.freezeSha, "freeze_sha_mismatch");
    let manifest;
    try { manifest = JSON.parse(manifestBytes.toString("utf8")); }
    catch { throw new PreparationError("invalid_manifest_json"); }
    const pins = receipt.pins = validateManifest(manifest, expectedPages);
    const bundle = await realpath(args.bundle);
    ensure(sha(await regularFile(bundle, "bundle_unreadable")) === pins.bundleSha256, "bundle_sha_mismatch");
    const selectorBytes = await readFile(SELECTOR_FILE, "utf8");
    ensure(sha(selectorBytes.replace(/\r\n/g, "\n")) === pins.selectorSha256, "selector_sha_mismatch");
    ensure(pins.langSha256 === langSha256, "lang_sha_mismatch");
    const langDir = await realpath(args.langDir);
    const language = await regularFile(join(langDir, "eng.traineddata"), "lang_unreadable");
    ensure(sha(language) === pins.langSha256, "lang_sha_mismatch");

    stage = "source";
    const sources = [];
    for (const page of manifest.pages) {
      pageId = page.id;
      sources.push(await verifySourceFile(page, root));
    }
    pageId = undefined;
    stage = "initialize";
    await mkdir(join(out, "images"));
    await writeFile(roster, "", { flag: "wx" });
    client = await start({ command: process.execPath, args: [bundle],
      env: { ...minimalEnv(), TCO_ALLOWED_ROOTS: root } });
    ensure(client?.initOk, "initialize_failed");
    const call = async (tool, input) => {
      const result = await client.callTool(tool, input);
      const code = typeof result?.code === "string" && /^(?:[a-z0-9_]{1,64}|rpc_-\d{1,16})$/.test(result.code)
        ? result.code : "invalid_tool_response";
      ensure(result?.ok === true, code);
      return result;
    };

    for (const [i, page] of manifest.pages.entries()) {
      const source = sources[i];
      pageId = page.id;
      stage = "index";
      counts.indexCalls++;
      const index = await call("index_image_artifact", { path: source.path, profile: "tolerant" });
      ensure(!index.image, "index_payload_invalid");
      await verifySourceEcho(index.structured, source, root);
      source.artifactId = index.structured.artifactId;

      stage = "original";
      counts.originalCalls++;
      const originalBytes = await getView(call, source, root, FULL, true);
      const original = await saveView(out, "images/" + page.id + ".png", FULL, originalBytes, "original");

      stage = "selector_ocr";
      counts.selectorReads++;
      const lines = await ocr(originalBytes, langDir);
      for (const { id, text } of page.questions) {
        questionId = id;
        stage = "select";
        const selection = select(lines, text, page.width, page.height);
        ensure(typeof selection?.matched === "boolean", "invalid_selection");
        const region = selection.matched ? validateBand(selection.band) : FULL;
        let first = original;
        if (region.width !== FULL.width || region.height !== FULL.height) {
          stage = "crop";
          counts.cropCalls++;
          const bytes = await getView(call, source, root, region, false);
          first = await saveView(out, "images/" + id + ".jpg", region, bytes, "crop");
        }
        const retry = first.kind === "crop" && RETRY.test(text);
        stage = "record";
        const row = { id, pageId, question: text, sourceSha256: source.sha256, first, original, retry };
        await appendFile(roster, JSON.stringify(row) + "\n");
        counts.questions++;
        if (retry) counts.retries++;
      }
      counts.pages++;
      questionId = undefined;
    }
    pageId = undefined;
    stage = "completion";
    ensure(counts.pages === expectedPages && counts.questions === expectedPages * 2 &&
      counts.pages === counts.indexCalls && counts.pages === counts.selectorReads &&
      counts.pages === counts.originalCalls, "incomplete_preparation");
  } catch (error) {
    receipt.failure = { code: codeFor(error), stage, pageId, questionId };
  } finally {
    if (client) {
      try {
        const exit = await client.close();
        ensure(exit?.code === 0 && exit.signal === null, "server_exit_failed");
      } catch {
        receipt.failure ??= { code: "server_exit_failed", stage: "close" };
      }
    }
    await writeFile(join(out, "receipt.json"), JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
  }
  ensure(!receipt.failure, receipt.failure?.code);
  return receipt;
}

async function main() {
  const flags = ["manifest", "freeze-sha", "source-root", "bundle", "lang-dir", "out"];
  const { values, tokens } = parseArgs({
    options: Object.fromEntries(flags.map((name) => [name, { type: "string" }])), tokens: true,
  });
  ensure(tokens.length === flags.length && flags.every((name) => values[name]) &&
    isDigest(values["freeze-sha"]), "invalid_cli_arguments");
  await prepareViews({ manifest: values.manifest, freezeSha: values["freeze-sha"],
    sourceRoot: values["source-root"], bundle: values.bundle, langDir: values["lang-dir"], out: values.out });
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  main().catch((error) => {
    const code = error?.code?.startsWith("ERR_PARSE_ARGS") ? "invalid_cli_arguments" : codeFor(error);
    process.stderr.write("B7 view preparation: " + code + "\n", () => process.exit(1));
  });
}
