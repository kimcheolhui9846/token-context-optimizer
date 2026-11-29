import { createHash } from "node:crypto";
import { lstat, mkdir, readFile, readdir, realpath, stat, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { parseArgs } from "node:util";
import sharp from "sharp";
import { minimalEnv, startServer } from "../src/mcp-view-comparison-client.mjs";
import { OVERVIEW_MAX_SIDE, overviewSize } from "../src/mcp-view-comparison-lib.mjs";

const viewNames = ["original", "overview", "region"];
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const validDigest = (value) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const validId = (value) => typeof value === "string" && /^[FC](?:0[1-9]|1[0-8])$/.test(value);
const positiveInt = (value) => Number.isSafeInteger(value) && value > 0;
const mimeTypes = { png: "image/png", jpeg: "image/jpeg" };
const sourceProfiles = new Set(["png-rgb8-tolerant-v1", "png-gray8-tolerant-v1",
  "jpeg-ycbcr8-tolerant-v1", "jpeg-ycbcr8-baseline-444-v1"]);

function requireCondition(condition, code) {
  if (!condition) throw new Error(code);
}

function inRoot(root, path) {
  const rel = relative(root, path);
  return rel !== ".." && !rel.startsWith(".." + sep) && !isAbsolute(rel);
}

async function loadInputs(args) {
  const planBytes = await readFile(args.plan);
  const freezeSha256 = sha(planBytes);
  requireCondition(freezeSha256 === args["freeze-sha"], "freeze_sha_mismatch");
  const plan = JSON.parse(planBytes.toString("utf8"));
  requireCondition(validDigest(plan?.bundleSha256), "invalid_plan_bundle_sha");
  requireCondition(Array.isArray(plan.rows) && plan.rows.length === 36 &&
    plan.rows.every((row) => validId(row?.id)) &&
    new Set(plan.rows.map(({ id }) => id)).size === 36, "invalid_plan_ids");
  const bundle = await realpath(args.bundle);
  const bundleSha256 = sha(await readFile(bundle));
  requireCondition(bundleSha256 === plan.bundleSha256, "bundle_sha_mismatch");

  const root = await realpath(args["source-root"]);
  requireCondition((await stat(root)).isDirectory() && !root.includes(";") &&
    root.trim() === root, "invalid_source_root");
  return { root, bundle, rows: plan.rows, freezeSha256, bundleSha256 };
}

async function prepareOutput(path, root) {
  const target = resolve(path);
  const parent = await realpath(dirname(target));
  const out = resolve(parent, relative(dirname(target), target));
  requireCondition(!inRoot(root, out), "output_inside_source_root");
  await mkdir(out).catch((error) => {
    if (error.code !== "EEXIST") throw error;
  });
  requireCondition((await lstat(out)).isDirectory(), "invalid_output_directory");
  requireCondition((await readdir(out)).length === 0, "output_not_empty");
  // Exclusive creation reserves this directory even if two runs start together.
  await mkdir(join(out, "images"));
  return out;
}

function failed(code, stage) {
  return { status: "error", kind: null, sha256: null, width: null, height: null, file: null, code, stage };
}

async function readSource(row, root) {
  const { sourceFile, sourceSha256, sourceWidth, sourceHeight } = row;
  requireCondition(validDigest(sourceSha256) && positiveInt(sourceWidth) && positiveInt(sourceHeight),
    "invalid_source_metadata");
  requireCondition(typeof sourceFile === "string" && !/[:\\\x00-\x1f]/.test(sourceFile) &&
    sourceFile.split("/").every((part) => part && part !== "." && part !== ".."), "invalid_source_path");
  const path = await realpath(resolve(root, sourceFile)).catch(() => null);
  requireCondition(path, "source_unreadable");
  requireCondition(inRoot(root, path), "source_outside_root");
  const bytes = await readRegularFile(path, "source_unreadable");
  requireCondition(sha(bytes) === sourceSha256, "source_sha_mismatch");
  const meta = await sharp(bytes, { failOn: "warning" }).metadata().catch(() => null);
  requireCondition(meta && Object.hasOwn(mimeTypes, meta.format), "source_format_invalid");
  requireCondition(meta.width === sourceWidth && meta.height === sourceHeight, "source_dims_mismatch");
  return {
    path, sha256: sourceSha256, width: sourceWidth, height: sourceHeight,
    byteLength: bytes.length, format: meta.format, mimeType: mimeTypes[meta.format],
  };
}

async function readRegularFile(path, code) {
  requireCondition((await lstat(path).catch(() => null))?.isFile(), code);
  const bytes = await readFile(path).catch(() => null);
  requireCondition(bytes, code);
  return bytes;
}

async function verifySource(echo, expected, root) {
  requireCondition(echo?.sha256 === expected.sha256, "source_sha_mismatch");
  requireCondition(echo.width === expected.width && echo.height === expected.height, "source_dims_mismatch");
  requireCondition(echo.byteLength === expected.byteLength && echo.format === expected.format &&
    echo.mimeType === expected.mimeType && sourceProfiles.has(echo.validationProfile) &&
    (!expected.validationProfile || echo.validationProfile === expected.validationProfile) &&
    typeof echo.artifactId === "string" && echo.artifactId.length > 0 &&
    (!expected.artifactId || echo.artifactId === expected.artifactId), "source_provenance_mismatch");
  requireCondition(typeof echo.path === "string" && isAbsolute(echo.path) && inRoot(root, echo.path),
    "ref_outside_root");
  const path = await realpath(echo.path).catch(() => null);
  requireCondition(path, "ref_unreadable");
  requireCondition(inRoot(root, path), "ref_outside_root");
  requireCondition(relative(expected.path, path) === "", "source_path_mismatch");
  return path;
}

function validateRegion(region, full) {
  if (region === null) return full;
  const { left, top, width, height } = region ?? {};
  requireCondition(Number.isSafeInteger(left) && Number.isSafeInteger(top) &&
    positiveInt(width) && positiveInt(height), "invalid_region");
  requireCondition(left >= 0 && top >= 0 && left <= full.width - width && top <= full.height - height,
    "region_out_of_bounds");
  return { left, top, width, height };
}

async function verifyJpeg(response, size, isOverview) {
  const { image, structured: { output } } = response;
  requireCondition(image?.mimeType === "image/jpeg" && typeof image.data === "string", "jpeg_payload_invalid");
  const bytes = Buffer.from(image.data, "base64");
  requireCondition(bytes.length > 0 && bytes.toString("base64") === image.data, "jpeg_payload_invalid");
  const digest = sha(bytes);
  requireCondition(output?.sha256 === digest, "jpeg_sha_mismatch");
  requireCondition(output.byteLength === bytes.length && output.format === "jpeg" &&
    output.mimeType === "image/jpeg" && output.quality === 75 &&
    output.encoder?.name === "jpeg-js" && output.encoder.version === "0.4.4" &&
    (!isOverview || output.resample === "area-average-v1") &&
    output.validation?.validationProfile === "jpeg-ycbcr8-baseline-444-v1" &&
    output.validation.format === "jpeg" && output.validation.mimeType === "image/jpeg" &&
    output.validation.channels === 3, "jpeg_provenance_mismatch");
  const decoded = await (async () => {
    const image = sharp(bytes, { failOn: "warning" });
    if ((await image.metadata()).format !== "jpeg") return null;
    return (await image.raw().toBuffer({ resolveWithObject: true })).info;
  })().catch(() => null);
  requireCondition(decoded, "jpeg_decode_failed");
  requireCondition([output, output.validation, decoded].every(({ width, height }) =>
    width === size.width && height === size.height), "jpeg_dims_mismatch");
  return { bytes, kind: "jpeg", sha256: digest, width: decoded.width, height: decoded.height };
}

async function getView(call, name, source, root, region) {
  const { artifactId } = source;
  if (name === "overview") {
    const response = await call("overview_image_artifact", { artifactId, maxSide: OVERVIEW_MAX_SIDE });
    await verifySource(response.structured?.source, source, root);
    return verifyJpeg(response, overviewSize(source.width, source.height), true);
  }
  const { left: x, top: y, width, height } = region;
  const response = await call("crop_image_artifact", { artifactId, region: { x, y, width, height } });
  const crop = response.structured;
  const path = await verifySource(crop?.source, source, root);
  requireCondition(crop.region?.x === x && crop.region.y === y && crop.region.width === width &&
    crop.region.height === height, "crop_region_mismatch");
  const isFull = x === 0 && y === 0 && width === source.width && height === source.height;
  requireCondition(crop.fullFrame === isFull && crop.status === (isFull ? "original" : "cropped"),
    "crop_kind_mismatch");
  if (!isFull) return verifyJpeg(response, region, false);

  requireCondition(!response.image && !Object.hasOwn(crop, "output"), "original_payload_invalid");
  const bytes = await readRegularFile(path, "ref_unreadable");
  const digest = sha(bytes);
  requireCondition(digest === source.sha256 && bytes.length === source.byteLength, "ref_sha_mismatch");
  return { bytes, kind: "original", sha256: digest, width, height };
}

// Only runner codes and the client's sanitized protocol codes may enter public records.
function errorCode(error) {
  return error instanceof Error && /^(?:[a-z0-9_]{1,64}|rpc_-\d{1,16})$/.test(error.message)
    ? error.message : "unexpected_error";
}

async function replayRow({ row, root, out, call }) {
  const { id } = row;
  let stage = "source";
  let source;
  try {
    source = await readSource(row, root);
    stage = "index";
    const index = await call("index_image_artifact", { path: source.path, profile: "tolerant" });
    await verifySource(index.structured, source, root);
    requireCondition(!index.image, "index_payload_invalid");
    source.artifactId = index.structured.artifactId;
    source.validationProfile = index.structured.validationProfile;
  } catch (error) {
    return { id, views: Object.fromEntries(viewNames.map((name) => [name, failed(errorCode(error), stage)])) };
  }

  const full = { left: 0, top: 0, width: source.width, height: source.height };
  const views = {};
  for (const name of viewNames) {
    let region;
    let view;
    try {
      region = name === "region" ? validateRegion(row.region, full) : full;
      view = await getView(call, name, source, root, region);
    } catch (error) {
      views[name] = { ...failed(errorCode(error), name), ...(region && { region }) };
      continue;
    }
    const { bytes, ...verified } = view;
    const ext = view.kind === "original" && source.format === "png" ? "png" : "jpg";
    const file = "images/" + id + "-" + name + "." + ext;
    await writeFile(join(out, file), bytes, { flag: "wx" });
    views[name] = { status: "ok", ...verified, file, region, sourceSha256: source.sha256 };
  }
  return { id, views };
}

async function main() {
  const flags = ["plan", "freeze-sha", "source-root", "bundle", "out"];
  const { values, tokens } = parseArgs({
    options: Object.fromEntries(flags.map((name) => [name, { type: "string" }])),
    tokens: true,
  });
  requireCondition(tokens.length === flags.length && flags.every((name) => values[name]) &&
    validDigest(values["freeze-sha"]), "invalid_cli_arguments");
  const input = await loadInputs(values);
  const out = await prepareOutput(values.out, input.root);
  const client = await startServer({
    command: process.execPath,
    args: [input.bundle],
    env: { ...minimalEnv(), TCO_ALLOWED_ROOTS: input.root },
  });
  let unavailable = !client.initOk;
  const call = async (tool, args) => {
    requireCondition(!unavailable, client.initOk ? "server_unavailable" : "initialize_failed");
    let response;
    try {
      response = await client.callTool(tool, args);
    } catch {
      throw new Error("invalid_tool_response");
    }
    // The client cannot detect a dead stdio peer until the request times out.
    if (!response.ok && response.code === "timeout") unavailable = true;
    requireCondition(response.ok, response.code);
    return response;
  };

  const results = [];
  let serverExit;
  try {
    for (const row of input.rows) results.push(await replayRow({ row, root: input.root, out, call }));
  } finally {
    serverExit = await client.close();
  }
  const okViews = results.flatMap(({ views }) => Object.values(views)).filter(({ status }) => status === "ok").length;
  const errorViews = results.length * viewNames.length - okViews;
  const receipt = {
    freezeSha256: input.freezeSha256, bundleSha256: input.bundleSha256,
    rows: results.length, okViews, errorViews, counts: client.counts(), serverExit,
    runtime: { node: process.version, platform: process.platform, arch: process.arch,
      sharp: sharp.versions.sharp, vips: sharp.versions.vips },
  };
  await writeFile(join(out, "views.jsonl"), results.map((row) => JSON.stringify(row)).join("\n") + "\n", { flag: "wx" });
  await writeFile(join(out, "receipt.json"), JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
  requireCondition(errorViews === 0, "incomplete_replay");
}

main().catch((error) => {
  console.error("B6 replay: " + (error.code ?? errorCode(error)));
  process.exitCode = 1;
});
