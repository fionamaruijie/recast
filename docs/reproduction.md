# Reproducing Recast

## Choose a scope

| Goal | Command from the repository root | Inputs and output |
|---|---|---|
| Recompute a small sample | `make demo` | Trimmed facts for 18 issuers in `tests/fixtures` → SQLite and pages in `demo/` |
| Render archived results | `make snapshot` | Reads `data/site.json` and renders local pages in `dist/` if no prior build exists |
| Run regression checks | `make test` | Uses the snapshot if needed. Run `python -m pytest -q -rs` for individual skip reasons |
| Recompute the full study | `make build` | Requires the original SEC cache. Writes local `facts.db` and `dist/` |

The small sample exercises the pipeline. The snapshot contains computed results, so rendering it does not independently reproduce the full calculation. Raw SEC responses, the full database, private workpapers and contact details are excluded. The optional exhibit utilities use Requests and Beautiful Soup. No network retrieval is required for the demo or tests. A later SEC download may differ from the historical snapshot.

## Trace a decision

1. Find BDX in the [review queue](../website/public/review_queue.csv). Compare the source accession numbers for the numerator and denominator. The revenue columns use dollars and the gap uses basis points.
2. Follow the filing links in that row. Match the fiscal year, unit and revenue line. Read the divestiture note before assigning the cause.
3. Inspect [reconcile.sql](../sql/reconcile.sql). A rate matching a pair from one filing within half a basis point can clear the version check. A discrepancy of 100 basis points defines the material subset. Smaller unsupported differences remain on hold.
4. Compare [early alerts](../website/public/early_alerts.csv) with [coverage gaps](../website/public/early_gaps.csv). An alert prompts review. It cannot release a rate. Unresolved alerts do not establish precision.

Seven cases offer a separate historical display based on a supported filing pair. Showing that comparison leaves the original decision unchanged. GE and Global Payments retain unresolved differences.

## Evaluate the evidence rules

The [frozen round](../eval/round4/) contains 32 numerical errors, 8 faulty explanations and 20 correct answers. On replay, revised rules caught 32 numerical errors and 4 faulty explanations, with no correct answers blocked. The same examples informed development, so the replay measures regression performance. A new blind set would be needed to estimate future performance.

Review hints request supporting evidence for ambiguous explanations. A verified quote can still support a misleading interpretation. Human review remains a separate step.

## Publication

The default branch holds the source. GitHub Pages serves the root of `gh-pages`. Its files match [website/public](../website/public/). An ordinary source commit leaves the public URLs unchanged. For a future release, compare the static output and check every existing filename before updating the publishing branch. Preserve the PDF name and all case links. Never publish the raw cache, local review files or credentials.

To check the published bundle offline, run `make snapshot`, then `python -m engine.portfolio` and `diff -qr website/public release/portfolio` in a clean checkout. The staging command writes only local output.
