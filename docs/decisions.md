# Architectural Decision Records

Every non-obvious technical choice is documented here with its rationale.
This file is the source of truth for interview and code-review questions.

---

## ADR-001 · Filter to GRCh38 only

**Decision:** Keep only rows where `Assembly = GRCh38`. Drop all `GRCh37` rows
before loading into PostgreSQL.

**Context:** ClinVar's `variant_summary.txt.gz` reports each variant twice — once
for GRCh37 and once for GRCh38 — with the same `VariationID` in both rows but
different chromosomal coordinates. If both rows are loaded, every aggregate query
(counts, percentages, TOP-N gene rankings) produces double the real number.

**Consequences:**
- `VariationID` is unique within the loaded table, which makes it a safe primary key.
- GRCh37 coordinates are not lost: they remain in the raw file and can be
  recovered from the original source URL recorded in `data/README.md`.
- Any downstream genomic coordinate query operates on a single, consistent build.

**Alternatives rejected:**
- *Load both assemblies, deduplicate on query*: pushes complexity into every SQL
  query and makes the read-only views harder to reason about.
- *Load GRCh37 only*: GRCh38 is the current reference; most downstream tools
  expect it.

---

## ADR-002 · PostgreSQL, not DuckDB or SQLite

**Decision:** Use PostgreSQL 16 as the storage backend, managed through
`docker-compose`.

**Context:** The project needs to demonstrate production-relevant SQL skills to
Optum, CRG and Novo Nordisk. It also needs a database role system
(`clinvar_readonly`) that is enforced by the engine, not by application code.

**Consequences:**
- Role-based access control (`GRANT`/`REVOKE`) is native and verifiable.
- `COPY FROM STDIN` provides fast bulk loading of the 2.5 M-row file.
- The setup requires Docker, which is a declared project requirement anyway.
- Local development has a slightly higher start-up cost than SQLite.

**Alternatives rejected:**
- *DuckDB*: excellent for analytics but has no server mode or role system;
  the safety architecture (ADR-005) requires a real role hierarchy.
- *SQLite*: no role system, no concurrent connections, not representative of
  production health-data infrastructure.

---

## ADR-003 · LLM — Ollama with `google/gemma-3-4b-it`

**Decision:** Run `google/gemma-3-4b-it` locally via Ollama for the text-to-SQL
layer.

**Context:** The project must run end-to-end without paying for API calls, and CI
must be fully reproducible. The model must fit within typical developer hardware
(8–16 GB RAM) and produce SQL that is good enough to answer the 40 evaluation
questions reliably.

**Why `gemma-3-4b-it` specifically:**
- 4-billion-parameter instruction-tuned model from Google DeepMind; released
  under the Gemma Terms of Use (permissive for research and portfolio use).
- Fits in ~6 GB RAM quantised, leaving headroom on a 16 GB machine.
- Instruction-tuned variant responds well to structured system prompts that
  include a schema context, which is the standard text-to-SQL pattern.
- The model family is actively maintained and versioned, so the exact
  `ollama pull google/gemma3:4b` command is reproducible.

**CI strategy:** The eval suite (`eval/run_eval.py`) commits its results JSON
to `eval/results/`. CI runs the unit and validation tests (Steps 4–6) with
`pytest` and the sample fixture — no model inference in CI. The eval is run
locally and results are version-controlled. This follows the standard pattern
for ML evaluation reproducibility.

**Alternatives rejected:**
- *OpenAI / Anthropic API*: costs money in CI, results vary with model updates,
  not reproducible without pinning the API version.
- *Gemini API (free tier)*: rate-limited; CI jobs can exceed the free quota
  if run repeatedly. Would require secret management in GitHub Actions.
- *sqlcoder-7b (Defog)*: strong SQL quality but needs ~10 GB RAM; more likely
  to OOM on constrained hardware. Can be substituted in `config/settings.yaml`
  without changing any other code.
- *Smaller models (1–2B)*: insufficient instruction-following quality for
  multi-condition SQL with NULL handling.

**How to swap the model:** Change `qa.model_name` in `config/settings.yaml`.
The `text_to_sql.py` module reads the model name from config; no code changes
are needed.

---

## ADR-004 · Streaming ingest with `polars`, not `pandas`

**Decision:** Parse and filter `variant_summary.txt.gz` using `polars` lazy
evaluation (streaming mode) rather than `pandas`.

**Context:** The uncompressed file is approximately 1.5 GB. Loading it fully into
a `pandas` DataFrame requires 3–4× the file size in memory due to object dtype
overhead — roughly 5–6 GB — which may OOM on a standard developer machine.

**Consequences:**
- `polars` lazy + streaming processes the file in chunks; peak memory stays
  below 1 GB regardless of file size.
- Column names are read from the header row (not positional), so new columns
  appended by NCBI in future releases are ignored automatically.
- `polars` expressions are easier to unit-test than `pandas` apply chains.

**Alternatives rejected:**
- *`pandas` with `chunksize`*: works but the API for streaming is awkward and
  dtype inference is unreliable on mixed-type columns.
- *`dask`*: adds a large dependency for a one-shot ETL task.

---

## ADR-005 · Safety architecture for the QA layer

**Decision:** The QA layer connects to PostgreSQL as the `clinvar_readonly` role.
Every generated query passes through a guard that enforces:
1. Only `SELECT` statements are accepted (AST check via `sqlparse`).
2. Only views listed in an allowlist may be queried (no direct access to base tables).
3. A `LIMIT` clause is injected if the query does not already contain one.
4. A `statement_timeout` is set per connection (default: 5 seconds).
5. Every query and its result row count are written to a query log table.

**Context:** The model can generate any SQL. Without guards, a prompt-injection
attack could read the entire table or — if connected as a privileged user —
modify or drop data. The safety requirement is a hard constraint, not a nice-to-have.

**Why two layers (role + application guard):** Defense in depth. The role boundary
is enforced by PostgreSQL itself regardless of application bugs. The application
guard provides structured error messages and logging above the DB layer.

**Consequences:**
- The read-only role cannot `INSERT`, `UPDATE`, `DELETE`, or `DROP` even if the
  application guard is bypassed.
- Base tables (`variants`) are not granted to the read-only role; only named
  views (`variants_grch38`, etc.) are accessible. This prevents schema
  enumeration attacks.
- The `LIMIT` injection means no query can return unbounded rows into the
  application memory.

---

## ADR-006 · Column selection — 15 of 40+ raw columns

**Decision:** Retain only the 15 columns defined in `docs/data_dictionary.md`.
All other raw columns are dropped during ingestion.

**Context:** The raw file contains 40+ columns, many of which are redundant,
assembly-specific, or not relevant to the question-answering use cases defined in
the README. Storing all columns would increase table size, make the schema harder
to document, and generate noisier prompts for the text-to-SQL model.

**How to extend:** Add a column to `docs/data_dictionary.md`, the
`001_schema.sql` `CREATE TABLE`, and the `COLUMNS_TO_KEEP` list in
`src/clinvar_qa/clean.py`. The data dictionary is the single source of truth.

---

## ADR-007 · Record-level provenance via `etl_runs` table

**Decision:** Every ingest run writes one row to an `etl_runs` table, and the
`variants` table carries an `etl_run_id` foreign key.

**Context:** File-level provenance (URL + checksum in `data/README.md`) is
sufficient for reproducibility but insufficient for data lineage audits. If the
ClinVar file is re-downloaded and re-ingested, it must be possible to identify
which database rows came from which run.

**Schema:**
```sql
CREATE TABLE etl_runs (
    run_id        SERIAL PRIMARY KEY,
    source_url    TEXT        NOT NULL,
    file_sha256   TEXT        NOT NULL,
    downloaded_at TIMESTAMPTZ NOT NULL,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    row_count     INTEGER     NOT NULL
);
```

**Consequences:**
- Each re-ingest is a full truncate-and-reload, not an upsert. The `run_id`
  increments with each load.
- The query log references `etl_run_id` so it is always clear which version of
  the data a query was run against.
- This is the minimum viable lineage model expected by the Prague data steward
  role description.

---

## ADR-008 · Public data only, no patient data

**Decision:** The project uses only NCBI ClinVar's public tab-delimited release.
No patient-level records, no clinical reports, no de-identified datasets.

**Context:** ClinVar's `variant_summary.txt.gz` is explicitly public-domain data
provided by NCBI/NIH. It contains aggregated classifications submitted by labs,
not individual patient records. The README and the LICENSE file both state this
explicitly.

**Reference:** https://www.ncbi.nlm.nih.gov/clinvar/docs/submit/ — NCBI's
data use policy confirms the tab-delimited summaries are freely redistributable
for research and educational purposes.
