# Paired product evidence replay

This retrospective diagnostic asks which annotated source evidence survives a caller-selected crop made by the shipped MCP. The historical A and D answers are fixed observations. No new model answers, human judgments or treatment effects are measured.

## Frozen assignment

- Use the assigned A bitmaps and the historical D window for the same family, question and input condition. Bind the product bundle at `976c403d30650b1aee1e16aa9db297d2ccfdc9ea` and verify the data against paper snapshot `8867a806f005ffcde8137fc0b454ef5d8ded251b`. Require all 144 A and 144 D file hashes and agreement between both providers’ recorded selection metadata and the common slot manifest. The model logs record dimensions, size and MIME, with no independent on-wire digest.
- Select the union of source-question-condition items on which A was right, D was wrong, and D did not request another view. Preserve both sets of model outcomes. Match one unique control per case from items on which both models were right on A and D, with no D requery.
- Visit failed tuple keys in ascending order. Minimize the ordered mismatch indicators for condition, domain, layout and template, then the control tuple. This is greedy without replacement and the first choices can constrain later pairs. Keep mismatches visible. The complete family-to-template mapping is frozen.
- Before collecting product output, commit the plan, the original reference rectangles and additional source-component rectangles. Derive component rectangles from the deterministic research SVG, using its text-box convention. A single printed run may contain both field and value. These retrospective annotations approximate text extents. A chart comparison may require more than the answer label.

## Endpoints and checks

1. Replay each of 18 historical failures and 18 controls against two fresh local MCP servers with the same pinned bundle. Request tolerant indexing, original, overview (maximum side 512), and the exact D window. The manifest uses left, top, width and height in assigned pixels. A missing D window requests the full source. The historical D arm could recompress a whole frame even when the product returns the original bytes.
2. Record each result or rejection, actual output dimensions and digest, with 108 view outcomes per run. Check original byte identity, output bounds, decoded images and same-environment consistency. Rejected views keep a missing geometry score. Report receipt and environment versions.
3. In half-open source coordinates classify gold and each supporting component as full, partial or absent. Edge-only contact is absent. Annotate original, overview and region views in an offline casebook for inspection. Source-space coverage does not test small-text readability. Do not attribute a model error to the product, or infer an accuracy change from paired diagnostic counts.
4. Report counts by group with separate denominators, per-model overlap, coordinate mismatches, and cases whose error cannot be explained by missing evidence. Audit the independent verifier using mutated outputs. Retain concrete examples with a reproducible regression check. Synthetic renders stay outside the published Git package. No hosted experimental calls or product behavior changes.
