# VirusWatch Chunk 3: scientific evaluation

Reproducible experiments for the manuscript *"Beyond Zero and Missing: Explainable Disease Trend
Analysis of Incomplete and Rotating Infectious Disease Surveillance Data in Pakistan"*
(`paper/manuscript.md`).

**Integrity rules.** No experiment writes to the database. Every experiment reads one frozen,
checksummed snapshot of **public** observations. Perturbations (masking, delays, injected rises)
are applied to in-memory copies. Restricted NIH bulletin data are excluded at export time by
row-level security (role `anon`) and appear in no experiment, figure, AI run or manuscript
result.

## Reproduce

```bash
pip install -r research/requirements.txt          # matplotlib (figures only)
python research/scripts/snapshot.py               # 1. freeze public data (read-only, role anon)
python research/scripts/run_experiments.py all    # 2. E0-E3 on the newest snapshot (~7 min)
python research/scripts/run_ai_eval.py            # 3. E4 (needs GEMINI_* in .env; ~30 model calls)
python research/scripts/make_figures.py           # 4. figures from saved results only
python research/scripts/verify_references.py      # 5. check every DOI against Crossref/DataCite
python -m pytest tests/research                   # integrity tests for the experiment library
```

`--snapshot research/data/snapshots/<id>` pins a specific snapshot. Each `research/results/<exp>/run.json`
records: snapshot id + SHA-256, source/date range/geography of every series, the full configuration
and its hash, seeds, engine methodology version and parameters, software versions, git commit
(and whether the tree had uncommitted changes) and execution time.

## Snapshot used in the manuscript

`data/snapshots/public_20261113T215145Z/` (2,752 rows; SHA-256 `c82fcfee5eafced17bbf45fe9a039f406e33b3018dfa0c626001c53864874e23`):
WHO FluNet (Pakistan, United States; 2024-12-30 to 2026-11-08) and CDC FluView (United States;
2023-10-01 to 2026-10-17). **Redistribution:** the CDC rows are U.S. Government work; the WHO
FluNet rows are under WHO's dataset terms (modification requires WHO's written authorization), so
this file must not be published until WHO confirms. The manuscript therefore cites the source
endpoints and the snapshot checksum rather than attaching the file.

## Experiments and status

| Id | What | Status |
|---|---|---|
| E0 | Descriptive profile of each series; method alert rates on real data; cross-source overlap | Complete |
| E1 | Missingness 5/10/20/30 % (random and 4-week blocks) x 3 handling policies x 4 methods, 30 replicates | Complete |
| E2 | Reporting delay 0/1/2/4 weeks (availability lag) | Complete; partial-reporting/revision delay **pending** (no revision history) |
| E3 | Semi-synthetic detection benchmark: injected +3/6/10 pp rises, 1 or 3 weeks, 50 replicates x 3 events | Complete (labels are the injected events) |
| E3b | Detection against independently labelled real events | **Pending**: no independent event labels exist for these series |
| E4 | AI assistant: general LLM vs VirusWatch (database + approved documents) | Automated scoring complete; **human review pending** (`results/e4_ai/review_sheet.csv`) |
| E4b | LLM with supplied research documents | **Not run**: no approved documents in the document store |

## Layout

```
research/
  config/experiments.json      all E0-E3 parameters (seed, series, rates, delays, injections)
  config/ai_questions.json     E4 question set (version 1.0)
  vwexp/data.py                snapshot loading; masking, zero-fill, prospective interpolation, injection
  vwexp/methods.py             prospective methods: VirusWatch engine + 3 comparators
  vwexp/metrics.py             metric definitions (quoted in the manuscript)
  scripts/                     snapshot, experiments, AI evaluation, figures, reference check
  data/snapshots/<id>/         frozen observations.csv + manifest.json (not for publication; see above)
  results/<exp>/               rows.csv, summary.csv, run.json (+ raw AI answers for E4)
  figures/                     PNG figures (300 dpi)
  paper/                       manuscript.md, references_verified.json
```
