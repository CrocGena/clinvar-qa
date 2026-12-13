# Architectural Decision Records

Every non-obvious technical choice is documented here with its rationale.
This file is the source of truth for interview and code-review questions.

---

## ADR-001 · Filter to GRCh38 only

**Decision** Keep rows where `Assembly = GRCh38`. For each `VariationID`, use
the first valid placement in source order.

**Context** ClinVar can report a `VariationID` on multiple assemblies and at
multiple placements within one assembly. Keeping one placement gives the
project a consistent coordinate system and one row per variant for counts.

**Consequences:**
- `VariationID` is unique within the loaded table. The ETL run records how many
  otherwise valid rows shared a Variation ID.
- GRCh37 coordinates and alternate GRCh38 placements remain in the raw file
  identified in [the data provenance notes](../data/README.md).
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

## ADR-003 · LLM — Ollama with `gemma3:4b`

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
- The model is available in Ollama with `ollama pull gemma3:4b`.

**CI strategy** CI verifies the fixture checksum and runs each reference query
against the sample in PostgreSQL. CLI tests use a stubbed Ollama response.
Run `python eval/run_eval.py` locally to score the live model against the
40 expected results. Each question and its reference SQL live in
[the evaluation suite](../eval/questions.yaml).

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

## ADR-004 · Stream TSV batches and clean them with Polars

The release loader reads the compressed file incrementally and resolves the
required columns from the TSV header. It filters to GRCh38 while reading and
reuses the Polars validators and cleaner on each batch. The batch size controls
how many source rows the Python loader processes at once.

The loader uses PostgreSQL `COPY` to stage cleaned batches in a temporary
table. PostgreSQL removes duplicate Variation IDs after staging, so the Python
loader can process repeated IDs across batches without tracking every ID in
memory.

---

## ADR-005 · Safety architecture for the QA layer

**Decision:** The QA layer connects to PostgreSQL as the `clinvar_readonly` role.
Every generated query passes through a guard that enforces:
1. Only `SELECT` statements are accepted (AST check via `sqlparse`).
2. Only views listed in an allowlist may be queried (no direct access to base tables).
3. A `LIMIT` clause is injected if the query does not already contain one.
4. A `statement_timeout` is set per connection (default: 5 seconds).

**Context:** The model can generate any SQL. Without guards, a prompt-injection
attack could read the entire table or — if connected as a privileged user —
modify or drop data. The safety requirement is a hard constraint, not a nice-to-have.

**Why two layers (role + application guard):** Defense in depth. The role boundary
is enforced by PostgreSQL itself regardless of application bugs. The application
guard provides structured error messages before or after query execution.

**Consequences:**
- The read-only role cannot `INSERT`, `UPDATE`, `DELETE`, or `DROP` even if the
  application guard is bypassed.
- Base tables (`variants`) are not granted to the read-only role; only named
  views (`variants_grch38`, etc.) are accessible. This prevents schema
  enumeration attacks.
- The `LIMIT` injection means no query can return unbounded rows into the
  application memory.

**Query logging** The CLI and live evaluator write one row per attempt when
`DATABASE_URL_QUERY_LOG` is set. The migration grants `clinvar_query_logger`
insert access to the log fields only. PostgreSQL generates the row ID and
timestamp. The QA role has no access to the log, and the logger has no read
access to the dataset. Log writes use their own connection and transaction.
They record elapsed time for model generation and SQL execution and the number
of result rows. Validation rejections and other errors are logged with a
missing row count. For successful queries, the runner reads the ETL run ID
through a metadata view outside the model's allowlist. It holds a read lock on
the variants until it has read both the answer and its ETL run ID, so a
concurrent import cannot replace the data between those reads. The app
preserves the original result or error if logging fails.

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

The [initial schema](../sql/001_schema.sql) tracks each load. The
[release migration](../sql/004_release_ingest.sql) adds the release identifier
and counts for the source, GRCh38, rejected, and duplicate rows. `loaded_at`
records the database import time. A local release file can have an unknown
`downloaded_at` value.

**Consequences:**
- The loader commits the release's `etl_runs` record and live rows in one
  transaction. On publication failure, PostgreSQL restores the previous rows.
- [Query logs](../sql/006_query_log_provenance.sql) reference the ETL run used
  for the answer. The run carries the release ID when known and the source
  checksum for a release or the sample.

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
