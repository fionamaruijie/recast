# Recast | Revenue growth across SEC filing versions

[Interactive study](https://fionamaruijie.github.io/recast/) · [Research note (PDF)](reports/Recast_Research_Note.pdf) · [Review queue (CSV)](website/public/review_queue.csv) · [SQL](sql/reconcile.sql) · [Tests](tests/)

**Can two accurate revenue figures turn growth into a decline?** A company can revise a prior year after a spin-off. If the preceding year has already dropped out of the income statement, a database that keeps only the latest value for each year can silently combine two different businesses.

### One example in 30 seconds

[BD, fiscal 2024](https://fionamaruijie.github.io/recast/bdx.html) · Revenue in millions of US dollars

| How the figures were selected | FY 2024 | FY 2023 | Growth |
|---|---:|---:|---:|
| Both years in the FY 2025 filing | 20,178 | 19,372 | **+4.2%** |
| Latest value for each year | 16,820 | 19,372 | **−13.2%** |

The later filing excluded $3,358 million from FY 2024 and did not present FY 2023. The first row measures growth on the earlier basis. Computing growth for the remaining business would also require a comparable FY 2023 denominator. The SEC supplies filing facts. The downstream choice of versions creates the discrepancy.

## What the study found

The study covers 503 issuers from June 2020 through December 25, 2026. Revenue checks supported 2,216 of 3,029 annual filings. Among issuers with comparable observations, **47 of 383** had at least one gap of a percentage point or more.

| Check | Historical result | Decision |
|---|---|---|
| [Quarterly warning](engine/early_checks.py) | 31 of 31 resolved baseline alerts preceded a material gap. Median lead time was 110 days. A tag repair raised coverage from 31 to 32 of 50. | Investigate early. The revised check still missed 18 events. |
| [Annual reconciliation](sql/reconcile.sql) | 98 of 2,549 rates triggered review. A same-filing comparison cleared 23 and left 75 on hold. | Keep the source pair and the reason for each decision. |
| [AI evidence checks](https://fionamaruijie.github.io/recast/ai.html) | The original rules caught 32 of 32 wrong figures during development. On fresh examples they caught 21 of 32 and blocked 8 of 20 correct answers. | Check quotes, periods, units and amounts. Route unsupported explanations to a person. |

Of the 75 holds, 50 met the one-point threshold and 26 reversed direction. Among those 50, the median error is 16.2 points. The SEC feed reproduced the input pair for 44 of the 50. The [source audit](data/source_check.csv) covers 264 figures. These are sample results. The study cannot estimate how often financial institutions publish such rates.

## Run locally

Use Python 3.12. After installing dependencies, the demo and tests run offline.

```sh
git clone https://github.com/fionamaruijie/recast.git
cd recast
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m engine.rebuild --demo
python -m pytest -q -rs
```

Open `demo/index.html` to explore the 18-company rebuild. Open [website/public/index.html](website/public/index.html) locally for the published study. Tests that require the full database or filing cache skip when those inputs are absent.

## Explore the repository

| Directory | Start here |
|---|---|
| [engine](engine/) | Python ingestion, [revenue validation](engine/anchor.py), review rules and report generation |
| [sql](sql/) | [Schema](sql/schema.sql), annual comparisons, [quarterly checks](sql/quarters.sql) and replication |
| [data](data/) | Evidence tables, filing references, review records and the archived display data |
| [tests](tests/) | [Trimmed SEC fixtures](tests/fixtures/), regression tests and publication checks |
| [eval](eval/) | [Frozen evaluation](eval/round4/), answer sets and scoring code |
| [reports](reports/) | Research note for readers who want the findings in one document |
| [website](website/) | Jinja templates, assets and a copy of the published site |
| [docs](docs/reproduction.md) | Reproduction instructions, review policy and limitations |

**Review status.** This portfolio demo has no completed human sign-offs. Two case reconciliations remain open. AI tools helped write code and draft text. The [review checklist](data/signoff.csv) records what a reviewer must verify. This independent study uses public SEC filings and provides no investment advice.
