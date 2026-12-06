# Original requery on fresh synthetic documents

The unit is one English document with six sites and unit counts. Each of 24 new documents receives one sum or maximum question and one named-site lookup. Two visual layouts, printed total present/absent and broad question type are fully crossed with three pages per cell. Maximum and lookup positions are balanced marginally. Source pixels and ledger answers are fixed before region extraction. The generator seed is 2026112907. All quantities are units, with no currency or localization. The small sample and shared templates support a descriptive pilot.

## Policies and outcomes

- **First view only** asks the original experiment's system instruction and question using the image returned for the existing research selector's window. If there is no selected window the first view is the original. A local English OCR pass at native resolution finds lines for the existing selector; historical studies used different OCR preprocessing. The MCP supplies the selected image.
- **Original requery** uses the identical first answer and requests a single fresh answer on the full image only for a cropped first view and a question containing the standalone word “total” or “maximum”. It replaces the first answer even if that turns a correct answer into a wrong one. Both requests contain one image, the same question, and no conversation history, gold or document identifier. Narrow lookups check that the policy leaves them alone.
- Report first-view kind and triggered count before scores. Fewer than six broad crops means insufficient opportunities to interpret efficacy. Keep all 48 questions for each completed model. Report gross recoveries, regressions, stable correct and wrong, abstentions, non-improving extra calls and costs separately per model. A correct first answer can incur an unnecessary call. A wrong answer can change to another wrong answer. Neither counts as recovery. Report extra calls per net recovery only when net recovery is positive.
- Include inputs, example cases, model-specific paired results and actual metered usage at list and cache-adjusted token prices. The endpoint does not return an invoice. There is one response per stage and snapshot. Only data preparation and offline scoring are repeated. Temperature zero is not a determinism claim.

## Frozen requests and cost

Use `gpt-4o-2024-11-20` (Chat Completions, high image detail) and `claude-haiku-4-5-20251001` (Messages) with the historical instruction, temperature zero and 40 output tokens. The fixed amount approved for both models together is USD 0.50 before tax. Each model has at most 48 first requests and 24 new full-image requests. A new paid request consumes a permanent reservation even if its charge or response is unknown.

| Snapshot | Image allowance | ASCII prompt bytes | Framing allowance | Reserved input | Reservation per request |
|---|---:|---:|---:|---:|---:|
| GPT-4o | 765 | 384 | 351 | 1,500 | $0.004150 |
| Haiku 4.5 | 1,150 | 384 | 466 | 2,000 | $0.002200 |

Preflight checks the fixed dimensions, prompt, digest, canonical request plan and total reservations. The maximum lifetime reservation is $0.4572. A shared exclusive lock and durable journal record an attempt before dispatch. An incomplete or ambiguous attempt halts paid progress. A wrong returned model or invalid usage is a protocol deviation and stays out of primary scoring. A provider failing an unbilled metadata/authentication preflight can resume independently when its exact snapshot is accessible. Keep missing predictions explicitly unavailable, and report completed model arms separately. No alternate models, automatic paid retries or merged release.

The dated experiment uses standard API pricing and sends only the generated images and fixed questions. [GPT-4o pricing](https://developers.openai.com/api/docs/models/gpt-4o) · [OpenAI image accounting](https://developers.openai.com/api/docs/guides/images-vision) · [Haiku 4.5 pricing](https://platform.claude.com/docs/en/models/haiku-4-5/overview) · [Claude image accounting](https://platform.claude.com/docs/en/build-with-claude/vision).

A truncated output (OpenAI length or Claude max_tokens) is a protocol deviation, retained with usage and excluded from primary scoring until reconciled. An unreadable HTTP response or transport failure is a separate unknown-delivery journal state.

Before any paid answers the first corpus freeze was corrected to remove a decorative record number visible in the pixel header. Only the header pixels changed; the ledger, questions, policy, layouts and scoring stayed identical. Both local view captures use the corrected corpus.
