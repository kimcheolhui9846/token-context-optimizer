# Token Context Optimizer

Codex plugin and local STDIO MCP server for origin-preserving context handling, with a
research suite that measures provider-billed tokens, accuracy and prompt-cache cost for
text and image evidence across context compaction.

The MVP indexes local UTF-8 text artifacts, records SHA-256 and line source maps, returns bounded source-backed excerpts, and blocks lossy summaries for exact-sensitive content.

The current research direction is **image context optimization first**, with paper
writing taking priority over feature development. Alongside the text MVP,
[restricted PNG/JPEG ingest, inspection, crop, and whole-image overview](docs/image-artifacts.md) provides
image validation, caller-selected `crop_image_artifact` regions, and
`overview_image_artifact` whole-image overviews, returned as
JPEG q75 with provenance and no file writes. Full-frame crop requests return the
original reference. Overviews use the integer `area-average-v1` resampler and are
not the research harness's `sharp`/`lanczos3` transformation. The plugin does not
perform OCR, select evidence, choose regions, or guarantee readability of exact
values. Use the overview only to orient a caller, then choose an in-bounds region
in original-image pixels for `crop_image_artifact`; the separate research harness
under `research/` implements its own transformations for the experiments below,
and the paper evaluates that harness path rather than the product crop/overview
tools. Video extension follows image implementation, evaluation, and explicit
user approval.

The default strict JPEG profile is intentionally narrow: baseline 8-bit YCbCr
JFIF with 4:4:4 sampling. Independent checked-in fixtures and their encoder
provenance are under `tests/fixtures/jpeg/`; fixture validation does not claim
image quality or hosted model performance.

JPEG indexing is also strict by default. An explicit `profile:"tolerant"` request
records `jpeg-ycbcr8-tolerant-v1` and accepts supported 8-bit YCbCr JPEGs with
4:4:4, 4:2:2, 4:4:0 or 4:2:0 sampling, extended sequential (SOF1) or progressive
(SOF2) coding, and APP0–APP15/COM segments. Segment names are listed once in
first-seen order in `ignoredSegments`; the first valid EXIF orientation (1–8) is
reported as `exifOrientation`, otherwise `null`. Orientation and ICC profiles are
not applied, so images may appear rotated; crop and overview coordinates use the
stored pixels. Validation is not corruption detection: the indexed SHA-256 and
`source_changed` on reread detect later byte changes. Compatibility note: before
this change a JPEG `profile:"tolerant"` request returned the strict record and ID;
it now returns a distinct tolerant record and ID, while strict IDs are unchanged.
Records are process-local memory only, and the image store has no size or count
bound: image metadata accumulates for the life of the server process. See [the image contract](docs/image-artifacts.md)
for the exact decoder accounting (strict 128 MiB, tolerant 256 MiB).
Tolerant JPEGs accept at most 64 SOS scans across the whole file; a 65th scan is
rejected as `jpeg_resource_limit` before decoding. There is no wall-clock limit:
accepted progressive scans still run synchronously, and the encoded-size and
decoder allocation ceilings do not bound CPU time.

PNG indexing is strict by default. Call `index_image_artifact` with
`profile:"tolerant"` for bounded ancillary-chunk tolerance; the result records
the actual `png-rgb8-tolerant-v1` profile, ignored chunk names, and alpha state.
Color information in `iCCP`, `sRGB`, `gAMA`, and `cHRM` is not applied;
physical-resolution metadata such as `pHYs` is also ignored. Strict RGBA remains partial-crop incompatible;
tolerant PNG RGB partial crops remain allowed; RGBA partial crops are allowed
only when every alpha byte is 255 (`opaque`). RGB records report `none`; RGBA
records with any alpha byte below 255 report `present`.

Tolerant mode also accepts a static, noninterlaced 8-bit grayscale PNG as
`png-gray8-tolerant-v1` (`channels:1`, `alpha:"none"`, `ignoredChunks` as above);
strict still rejects grayscale. tRNS, gray+alpha, palette, 16-bit/low-bit and
interlaced PNGs remain `unsupported_png_profile`. Stored sample values are used
without color management, so an original with gamma or a gray ICC profile may look
different in brightness from a color-managed viewer. Partial crops and overviews
expand gray samples to neutral RGB only in the output-sized buffer and encode the
usual q75 JPEG; the MCP output schema gains a fifth `png-gray8-tolerant-v1` union
member, which consumers pinning the old schema must handle.

## Research Status

Three experiments have been run with GPT-4o and Claude Haiku 4.5; experiments 2
and 3 were preregistered and analyzed with paired bootstrap 95% confidence intervals.
The [Korean paper draft](docs/research/image-first-paper-draft.ko.md) reports all
three. The findings are limited to these providers and conditions, and negative
results are reported as measured.

| Experiment | Design | Main result |
|---|---|---|
| 1. Billed image tokens (RQ1) | 66 transformed images: 49 grid points, 10 boundary cases, 7 JPEG q75 resends | GPT-4o detail high matched the public accounting rule in 66/66 cases; Haiku 4.5 billed 3 tokens more than predicted for single-image requests; all 7 PNG/JPEG q75 resend pairs billed the same |
| 2. Single query (RQ2) | 36 held-out families × 4 input conditions | Region selection plus original requery (D) reduced input tokens relative to the assigned original (A) by 23.0% (GPT-4o) and 43.8% (Haiku 4.5); non-inferiority at the −5 pp margin was not established for either provider |
| 3. Agent sessions (RQ3) | 24 held-out 8-turn sessions; late recall = turns 6–8 | Compaction alone (S1) lowered late recall relative to keeping all context (S0) by 79.2 pp (GPT-4o; 93.1% → 13.9%) and 20.8 pp (Haiku 4.5). Source-preserving retrieval plus compaction (S3) raised GPT-4o late recall to 81.9%, +68.1 pp [+58.3, +77.8] over S1; Haiku 4.5 was not supported, +1.4 pp [−15.3, +18.1]. Non-inferiority of retrieval alone (S2) against S0 was not established for either provider. S2 per-session cost saving relative to S0 fell from 28.5% at list price to 9.1% with prompt caching for GPT-4o; for Haiku 4.5 it went from −33.0% to −266.4%, a cost increase |

| Document | Contents |
|---|---|
| [Paper draft (Korean)](docs/research/image-first-paper-draft.ko.md) | Evidence-linked master draft for all three experiments |
| [Experiment 1 results](research/results/rq1-sweep-001/README.md) | Billed-token sweep and accounting comparison |
| [Experiment 2 results](docs/research/2026-10-16-experiment2-results.md) | Single-query held-out appendix |
| [Experiment 3 protocol](docs/research/2026-10-15-experiment3-protocol.md) and [results](docs/research/2026-10-15-experiment3-results.md) | Session design and held-out appendix |
| [Research documents index](docs/research/README.md) | Reading order for papers, protocols, decision memos and raw evidence |

## Tool Behavior

`query_artifact` returns up to five source excerpts around positive matches tied for the highest score by default. Candidates are retained in file order; lower-scoring lines are not added. Set `maxExcerpts` to an integer from 1 through 20 to change the cap. `maxExcerpts: 1` preserves the legacy first span and can still report omitted ties in `moreMatches`. After NFKC normalization and lowercasing, each query term starts with a letter, number or `_./:-` and keeps the combining marks that follow it, so a Hindi, Thai or voweled Arabic word stays one term instead of splitting into consonant fragments. Terms are still scored as substrings of each normalized line, one point per matching term: a term can match inside a longer word or before further marks, and a term whose marks differ from the source text may stop matching while other query terms still score. A combining mark never starts a term, so a stand-alone mark or a variation selector after an emoji is not a term. The MCP tool accepts `contextLines` from 0 through 10, while direct `queryArtifact` calls accept any non-negative safe integer, default to 2 when it is omitted, and throw `contextLines must be a non-negative safe integer` for other values, including `null`, before the artifact store is read.

The first accepted excerpt uses the earliest fitting highest-score anchor. When the earliest anchor fits, its legacy context-first span is preserved and overlapping later context may expand it; an oversized earliest anchor is skipped in default multi-excerpt mode, while explicit `maxExcerpts: 1` preserves the legacy refusal. Later excerpts are whole-line windows fitted into the shared `maxTokens` budget, with shared text counted once. `moreMatches` appears only when tied anchors remain uncovered and reports their exact count plus the first 20 line numbers; it is absent for unique best matches and complete coverage. A no-fit multi-tie response keeps the legacy `complete_span_required` or `source_span_exceeds_budget` fallback and adds omission metadata, while partial success keeps `warnings: []` and `fallbackReason: null`. The metadata is outside `estimatedTokens`, which sums estimated token counts for returned excerpt texts; each source map retains complete UTF-8 line boundaries.

`estimate_context` and `classify_context` receive text inline over STDIO. The
pinned MCP SDK (`@modelcontextprotocol/server` 2.3.0) checks the unread buffer
plus the incoming chunk against a 10 MiB (10,485,760-byte) cap before splitting
on LF and parsing JSON. The cap counts the UTF-8 bytes of the serialized JSON,
including any escape sequences and the framing LF. If the cap is exceeded, the
transport discards the buffer before reading the affected request ID, so no
JSON-RPC error response is sent for that request. The client may report a
transport error or a closed connection. For larger text, use a file under an
allowed root with `index_artifact` and `query_artifact`.

For files on disk, `index_artifact` has a separate, inclusive 10 MiB
(10,485,760-byte) limit for valid UTF-8 text. See the indexed-record memory
estimate below for how the number of lines affects memory use.

Split larger files at UTF-8 character boundaries. Keep each chunk within the
byte limit and, when possible, split between complete lines without breaking a
CRLF pair. Record the original file's SHA-256 and each chunk's path, SHA-256,
1-based starting line, and 0-based starting byte in the original. The tool
returns chunk-relative coordinates. For a split at a line boundary, add the
chunk's starting line minus one to each returned line number and add its
starting byte to each returned byte offset. For example, if a chunk starts at
original line 2 and byte 10,485,760, its line 1 and byte 0 map to those original
coordinates. If one line exceeds the limit, mark excerpts from the split line as
partial and check the exact text and byte range against the original before
citing it. A search term divided across chunks may require checking the original.

For example, version 0.1.0 at [commit `5e1074c`](https://github.com/kimcheolhui9846/token-context-optimizer/commit/5e1074cb769c084494327623e63704e956331f71)
returned this `tools/call` `result` for a 10,485,761-byte file.

```json
{
  "content": [{ "type": "text", "text": "File exceeds maxBytes limit: 10485761" }],
  "isError": true
}
```

Check `result.isError` to detect a tool failure. In this version, the diagnostic
reports the file size in bytes and the response has no separate size error
code. The diagnostic text is version-specific. A client that needs to identify
oversized files can compare the local file's byte length with the limit.

Indexed text records live in a process-local store with a 256 MiB estimated-bytes bound (each record is estimated as `2 * byteLength + 160 * lineCount + 32768` bytes). When the bound is exceeded, the least recently queried or indexed records are evicted; a single record larger than the bound is kept alone until the next index. A query or summary for an evicted ID returns `Artifact not indexed: <id>`; index the original again. The same ID comes back only when the file has the same canonical path and unchanged bytes (the ID is derived from both); a moved or edited file gets a new ID, so compare its SHA-256 with the recorded one and treat a different hash as a new version, as the optimize-context skill describes. The bound is an estimate of stored records, not a cap on process memory: indexing a large file temporarily uses more, and a 10 MiB file of empty lines alone is estimated at about 1,620 MiB. See [the design notes](docs/design.md) for the limits.

## Development

```powershell
npm.cmd install
npm.cmd test
npm.cmd run build
npm.cmd run smoke:mcp
npm.cmd run validate:plugin
npm.cmd run benchmark
```

Node.js requirements differ by role:

- Runtime (the installed MCP server): `engines.node` is `>=22.0.0`.
- Development and tests: the dev tools declare a narrower range. Vite 7.3.7 requires `^20.19.0 || >=22.12.0`, and Vitest 4.1.12 requires `^20.0.0 || ^22.0.0 || >=24.0.0`, so use Node 22.12 or later and avoid Node 23. The installed bundle was verified on Windows x64 with Node 22.0.0 and 24.18.0. The full development gate was run on Node 24.18.0.

## License

MIT. See [LICENSE](LICENSE).

## Codex Components

- Plugin manifest: `.codex-plugin/plugin.json`
- MCP config: `.mcp.json`
- Skill: `skills/optimize-context/SKILL.md`

Build before packaging the plugin because `.mcp.json` points to the checked-in bundle at `bin/token-context-optimizer.mjs`.

Third-party license notices travel inside that bundle, so an installed copy carries them too. `npm run build` writes them into the leading comment of `bin/token-context-optimizer.mjs` from the esbuild metafile: the license files of every bundled package at its installed version, and, for code that the MCP SDK ships pre-bundled in its own dist files (such as ajv and content-type), the exact-version texts kept in `docs/licenses/vendored/` and pinned by `docs/licenses/vendored-components.json`. The build fails if a bundled package has no license file, or if a recognised `#region` marker for pre-bundled code cannot be matched to an exact version with a recorded license. Pre-bundled code that a dependency ships without such a marker is not detected, so a dependency upgrade still needs a separate check of the upstream dist layout. This covers notice presence only; it is not a legal license review. The project's complete MIT license is also embedded under the clearly marked `Project license (MIT) for token-context-optimizer (source: LICENSE)` section in the leading bundle comment, with the root [LICENSE](LICENSE) as its source of truth.

Set `TCO_ALLOWED_ROOTS` to one or more workspace roots separated by `;` before using `index_artifact` or the image tools. The server blocks indexing when `TCO_ALLOWED_ROOTS` is unset or empty; text indexing reports the configuration message, while image tools retain their `path_denied` response. Direct API calls that omit `allowedRoots` retain the current-working-directory default. The server intentionally separates the plugin install directory from the files Codex is allowed to index.

## Local Install

Build, install, and verify the plugin locally:

```powershell
npm.cmd run build
npm.cmd run install:local
npm.cmd run verify:installed
```

The default install copies the plugin to `%CODEX_HOME%\plugins\token-context-optimizer` when `CODEX_HOME` is set, otherwise `%USERPROFILE%\.codex\plugins\token-context-optimizer`. It also creates or updates a personal marketplace so the ChatGPT desktop app can surface the plugin from a local source.

After the default install, restart the ChatGPT desktop app, open the Plugins Directory, select the personal marketplace source, and install or refresh `token-context-optimizer`. Start a new chat after reinstalling so Codex picks up the updated skills and bundled MCP server.

`verify:installed` verifies the staged marketplace source directory that this repository writes and launches the MCP server from that directory. It does not prove that ChatGPT has copied the plugin into its cache or loaded the cached copy; use the desktop app install or refresh step above for that host boundary.
To check for stale skill text, compare the SHA-256 of `skills/optimize-context/SKILL.md`
in the staged source and the host cache with the intended checkout, using the
same line-ending convention for all three.

Use an explicit destination for testing or custom installs:

```powershell
npm.cmd run install:local -- --target C:\path\to\token-context-optimizer --marketplace C:\path\to\.agents\plugins\marketplace.json
npm.cmd run verify:installed -- --plugin-root C:\path\to\token-context-optimizer
```

Custom targets must declare their discovery intent. Use `--marketplace` to write a marketplace entry, or pass `--no-marketplace` for staging-only tests that must not write a marketplace file:

```powershell
npm.cmd run install:local -- --target C:\path\to\token-context-optimizer --no-marketplace
```

Destination resolution order:

1. `--target` for install or `--plugin-root` for verification.
2. `TCO_PLUGIN_INSTALL_DIR`.
3. `%CODEX_HOME%\plugins\token-context-optimizer`.
4. `%USERPROFILE%\.codex\plugins\token-context-optimizer`.

Marketplace resolution order:

1. `--no-marketplace` disables marketplace writes.
2. `--marketplace <path>`.
3. `TCO_PLUGIN_MARKETPLACE_PATH`.
4. `<parent-of-CODEX_HOME>\.agents\plugins\marketplace.json` for default installs when `CODEX_HOME` is set.
5. `%USERPROFILE%\.agents\plugins\marketplace.json` for default installs without `CODEX_HOME`, `--target`, or `TCO_PLUGIN_INSTALL_DIR`.

The installer copies only runtime plugin files: `.codex-plugin/plugin.json`, `.mcp.json`, `bin/token-context-optimizer.mjs`, and `skills/optimize-context/SKILL.md`. Unknown CLI options, duplicate options, and unexpected positional arguments fail before any default install path is used.

For safety, the installer copies runtime files from the checked-in repository root, not the caller's current directory. It preflights every runtime source before changing the target, including duplicate-key rejection and semantic contract checks for `plugin.json`, plus a canonical `.mcp.json` descriptor check. It accepts new, empty, or already-owned `token-context-optimizer` plugin directories, rejects non-empty unrelated targets, rejects unexpected files inside managed runtime directories (`.codex-plugin`, `bin`, `hooks`, and `skills`), rejects hard-linked or non-file runtime destinations, rejects symlinked destination components, and restores existing runtime files if a later copy fails. Marketplace updates reject duplicate raw JSON members and replace every existing `token-context-optimizer` entry with one canonical local entry.

Run local installs as a single-writer maintenance operation while ChatGPT desktop is not loading the plugin, then restart the app after install or refresh.

The installed verifier requires each runtime entry to be a regular, non-hard-linked file physically inside the plugin root, rejects unexpected files inside managed runtime directories, reads `.codex-plugin/plugin.json` with duplicate-key rejection, requires `skills` to point at the installed `./skills/` directory, rejects manifest `hooks`, and requires its MCP reference to point at the installed `.mcp.json`. The `.mcp.json` descriptor must be canonical before and after parsing: no duplicate JSON object members, exactly one top-level `mcpServers` map, exactly one `token-context-optimizer` server, and exact `command`, `args`, `cwd`, and `env_vars` values with no extra executable metadata. The verifier strips inherited Node and platform loader execution hooks, rejects configured MCP `env`, indexes a temporary workspace file only when that fixture is outside the plugin root, cleans up that fixture, and confirms plugin-root files are denied when `TCO_ALLOWED_ROOTS` points elsewhere. The smoke MCP harness also cleans up its temporary install and workspace roots on success and setup failure.

The installed verifier also checks the image tool surface as a functional smoke. A single `tools/list` response must be an array of tools with non-empty string names and no duplicates, and must include all nine current tools (`estimate_context`, `classify_context`, `index_artifact`, `query_artifact`, `summarize_artifact`, `index_image_artifact`, `inspect_image_artifact`, `crop_image_artifact`, `overview_image_artifact`). Extra well-formed tools are allowed; `nextCursor` pagination is not followed, so required tools on a later page count as missing. The verifier writes a 2x2 RGB PNG it generates itself and checks that a strict `index_image_artifact` returns the canonical path, SHA-256, byte length, 2x2 RGB dimensions, and `png-rgb8-static-v1` it computed in advance. `overview_image_artifact` with `maxSide` 64 must return a text and an `image/jpeg` item whose bytes start with SOI and end with EOI, match the reported byte length and SHA-256, report 2x2 output, and repeat the indexed source record. A 2x2 source is not downscaled, so this does not test resampling or pixel accuracy, and the marker and self-hash checks are not full JPEG validation. Finally, `index_image_artifact` on a PNG outside the allowed workspace and on the installed `plugin.json` must each return exactly one `path_denied` text item with `isError` and no structured content or path detail. Temporary workspace and outside roots are removed on success, failure, and timeout, and only when they are direct children of the temp directory with the verifier's prefix.

A passing result is a functional smoke of the installed runtime. It does not prove installation authenticity, host cache activation, or exact release identity: a server that fakes every expected response, or a same-version bundle with different bytes, can still pass.

### First session and recovery

1. Set `TCO_ALLOWED_ROOTS` to your workspace before starting the host so the MCP server inherits it. For a staged copy, run `verify:installed` against that copy. To use the plugin in ChatGPT, complete the install or refresh step above and start a new chat.
2. Save these three lines in a UTF-8 file named `guide.txt` in the workspace.

   ```text
   Intake complete.
   Bluebird shipped.
   End.
   ```

   Call `index_artifact` with the absolute path to the file and save the returned path and SHA-256. Pass its `artifactId` to `query_artifact`, substituting it in the arguments below. The first excerpt should contain `Bluebird shipped.` and report line 2 for both `sourceMap.startLine` and `sourceMap.endLine`.

   ```json
   {"artifactId":"<returned text ID>","query":"Bluebird","maxTokens":64,"contextLines":0}
   ```

   Change line 2 in the same file to `Bluebird pending.` and repeat the query using the first ID. It still returns `Bluebird shipped.` with the original SHA-256. Both `query_artifact` and `summarize_artifact` use the indexed snapshot. For this short file, the summary is empty. Use the query excerpt for a quotation. Its line numbers and byte offsets refer to the version identified by the returned SHA-256.

   To cite the current file, read the authorized original directly or call `index_artifact` again on the same canonical path. Compare the full SHA-256 from re-indexing with the one you saved. In this example the hashes differ. Repeat the query with the returned ID to cite `Bluebird pending.` on line 2 with its updated hash.

3. For a supported RGB PNG (or a tolerant 8-bit grayscale PNG), call `index_image_artifact` with its path and save its SHA-256 and validation profile. Pass the image ID to `inspect_image_artifact` to check the source and to `overview_image_artifact` for orientation. If you need a detail, choose a rectangle in original-image coordinates and pass it to `crop_image_artifact`. A supported partial crop returns a JPEG. A full-frame crop returns an original reference. Read the original to verify exact values.
4. A server restart clears both indexes. A text record can also be evicted during a session. Re-index the authorized original at its canonical path, using the same profile for an image. Compare its SHA-256 with the one you saved, then use the returned ID. A different hash identifies a new version. If the original is unavailable, label any saved excerpt as historical and the current value as unverified.

## Research Tooling

Dataset validation, offline scoring and pilot structure auditing are documented in
[dataset format](docs/research/dataset-format.md), [scoring](docs/research/scoring.md)
and [development seed](docs/research/development-seed.md). Registered public excerpt
checks are documented in [exact checks](docs/research/exact-checks.md). The seed contains 12
bilingual development families, not a completed pilot or model performance result.

[Offline run planning](docs/research/run-planning.md) validates configuration and
generates reproducible preview schedules, with no provider calls. The
[approved contract](docs/superpowers/specs/2026-09-09-research-run-preflight-design.md)
separates preflight checks from authorization: `dispatchAllowed` is always false.
A provider runner and spending enforcement remain separate work. The implemented
[paired-success point estimate and coverage](docs/research/paired-success.md) is
diagnostic only; inferential paired analysis remains separate work.

[Offline mock runs](docs/research/mock-running.md) now exercise virtual deadlines,
reservations, unknown costs and explicit not-started slots without provider calls.
After building, run `npm.cmd run mock:research -- <dataset> <configuration> <scenario>`.
The report is explicitly synthetic and is not an evaluation ledger or proof of
real billing safety. The [contract](docs/superpowers/specs/2026-09-09-research-mock-runner-design.md)
and [TDD implementation plan](docs/superpowers/plans/2026-09-09-research-mock-runner.md)
record the boundaries and verification process.

## Paper And Experiment Plan

Start with the [Korean image-first paper draft](docs/research/image-first-paper-draft.ko.md),
the [image evaluation protocol and development roadmap](docs/research/image-first-evaluation-protocol.md),
and the [primary-source register](docs/research/image-first-sources.md).

The draft evaluates artifact-aware external image processing for document, chart,
and UI questions and reports the measured results summarized in
[Research Status](#research-status). The image evaluation protocol is the historical
pre-execution design; the executed protocols and results are linked above. If
priorities conflict, the paper's research question and evaluation requirements take
precedence.

The earlier text-research proposal studied **layered adaptation**: weight changes through fine-tuning,
workflow instructions through skills, tool access through MCP, and distribution through
plugins. These are different interventions, not four interchangeable models to rank.
The [paper plan](docs/research/2026-09-07-llm-finetuning-plugin-mcp-skills-paper-plan.md)
covers background, the framework, this implementation, evaluation and limitations.
Background/design can be drafted now; results require real traces and blinded grading.
The [supplied-paper review and research application notes](docs/research/literature/2026-09-12/README.md)
cover four versioned PDFs, their limitations, and a separate
[agent-context hypothesis assessment](docs/research/literature/2026-09-12/05-agent-context-hypothesis.md).
This bounded reading set is not an exhaustive related-work search or novelty proof;
the broader novelty assessment remains incomplete. The experiments proposed in that
text plan, including the fresh-agent versus persistent-context comparison, were not
run; the research direction moved to the image study above.

Image bytes, internal visual tokens, provider-reported usage, and monetary cost are
different measurements. Text and image fixture tests do not establish hosted answer
quality or billing savings; the hosted measurements above cover only the providers,
models and conditions reported in the paper.

The earlier [layered-adaptation paper plan](docs/research/2026-09-07-llm-finetuning-plugin-mcp-skills-paper-plan.md)
and [text experiment protocol](docs/research/2026-09-07-layered-adaptation-evaluation-protocol.md)
remain historical, separate research records. Their model recommendations, dataset
sizes, mock traces, and engineering results are not image-study evidence. Existing
text functionality and regression checks remain in place.

## Superpowers Use

Use this optimizer as a context-loading helper inside Superpowers workflows. It can reduce large logs and documents before brainstorming, planning, debugging, review, or verification, but it must not replace those workflow gates or summarize exact evidence lossily.
