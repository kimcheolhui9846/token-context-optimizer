# B7 lookup fallback study

- Tier E · Synthetic English lookup crops and potential evidence recovery. Parent is Draft #181, commit c30b0c7. No plugin or manuscript code changes and no hosted reader experiment calls.
- The plan, method and corpus were committed before the selector saw fresh pages. The separate gold ledger was excluded from both input directories. Run 1 was pinned before scoring, run 2 was the reproducibility check.
- Astra owned design and final verification. Claude Code Opus 5.5 requested plan changes and then passed the revised protocol. Sol authored the generator, score join and Python fixtures. Claude Sonnet 5.5 authored the OCR rule and runner and fixed an out-of-bounds zero-sized box before corpus freeze.
- The pinned selector used 24 fresh source pages and 48 questions. The 24 lookups had 22 distinct first-view digests. The other 24 questions served the existing preparer contract.
- Evidence coverage was 7/24 initially and 16/24 after 9 projected original requests. All 9 requests addressed missing evidence. All 8 numeric distractions kept a crop missing the requested row; always requesting the original would cover 24/24 with 24 requests, including 7 redundant.
- New corpus and official traces were byte-identical where expected: both guard runs produced identical traces, with 24 OCR crops, zero OCR exceptions and zero hosted calls. A separate Python reconstruction checked gold masks against visible glyphs and re-scored every stored pair.
- Historical q044 (ELM, 22) falls back. Fresh q044 (MAPLE, 21) is a different question on a different source and had evidence from the start. Group counts are descriptive for the designed mix.
- Fixtures: targeted Python 7/7 and Node 18/18; historical B7 Python 3/3 and Node 27/27. Full research tests passed 188/188. Root npm tests passed 4,640, with 5 skipped. Build, typecheck, MCP smoke, plugin validation and benchmark passed.
- A Sol unrestricted parallel root test run had four timeouts; affected files then passed 78/78 with one worker. The coordinator used two workers for the full repository gates.
- One Windows preload path failed before the selector started and produced no fresh views. Forward-slash normalization fixed the local runner; the published protocol, corpus and first official OCR run were preserved.
- Sonnet independent recount PASS confirmed the arithmetic and the byte-exact public replay. Its notes on ID reuse, repeated crop hashes, target-row interpretation and the original-return assumption are addressed in the results.
- Opus milestone PASS. The report labels projected original access, the single plain opportunity, repeated first-image hashes and distinct q044 items. Both number patterns are anchored and all six allowed site names are alphabetic. The randomized local verification receipt is unique to each reviewer execution.
- Read the [findings and replay commands](../../../research/results/b7-lookup-guard/README.md) and [frozen plan](../../../research/plans/2026-11-30-b7-lookup-guard.md).
- Next decision is whether to compare table-body and quantity-column verification on new fixed pages. This experiment supports leaving the current product rule in place.
