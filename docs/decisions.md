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

**Query logging** The CLI, web service, and live evaluator write one row per attempt when
`DATABASE_URL_QUERY_LOG` is set. The migration grants `clinvar_query_logger`
insert access to the log fields only. PostgreSQL generates the row ID and
timestamp. The QA role has no access to the log, and the logger has no read
access to the dataset. Log writes use their own connection and transaction.
They record elapsed time, execution source, outcome, and result row count.
The web service attaches the authenticated application user. New entries omit
question text, generated SQL, and bound values. The runner reads the snapshot
through a metadata view outside the model's allowlist and holds a read lock
until the answer is fetched. This keeps the answer and its provenance aligned
during an import. The app preserves the original result or error if logging
fails. See the [PostgreSQL locking documentation](https://www.postgresql.org/docs/16/sql-lock.html).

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

**Context:** The project reads the public, summary-level ClinVar variant TSV
distributed by NCBI. The interface displays variant records for research use.
Clinical advice and individual care requests are outside the application scope.
[NCBI ClinVar download scope](https://www.ncbi.nlm.nih.gov/clinvar/docs/downloads/)

---

## ADR-009 · Authenticated web access and metadata-only history

The optional FastAPI service uses the existing Pydantic stack for versioned
JSON contracts and shares the same question pipeline as the CLI. The browser
uses local static HTML, CSS, and JavaScript. An adapter exposes structured
research results to integrations. Questions use typed request bodies, and
there is no endpoint for accepting SQL directly. [FastAPI static files](https://fastapi.tiangolo.com/tutorial/static-files/)

Each user has a revocable, randomly generated bearer token. PostgreSQL stores
its SHA-256 digest. The browser holds the token in memory and sends it in the
authorization header. An operator provisions users with the database owner
connection. The web service has a dedicated `clinvar_team` login for account
lookup and metadata history. It filters history by authenticated user ID for
researchers. Application administrators can view team history, and
database roles remain separate from application roles. Network deployment
requires HTTPS and host access controls. [OWASP REST security guidance](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)

New logs omit question text, SQL, result values, and credentials. Team history
exposes only attributed metadata. A 30-day default can be enforced through an
operator-scheduled prune command with an explicit apply option. Older raw logs
remain in PostgreSQL for privileged operators to handle under their policy.

---

## ADR-010 · One active release and a bounded compressed archive

An alternative is a database partition for every release. It would provide
immediate historical queries and would require storing and indexing multiple
full copies. The chosen design keeps one live set of variants. The database
retains ETL metadata, and the update job retains a bounded set of compressed
files named by SHA-256. A historical evaluation restores the selected archive
in a dedicated database, which costs time and keeps production storage
independent of how many releases have been published.

The update job takes an operator-approved release manifest with an exact
checksum and a minimum row count. It downloads from the NCBI TSV directory,
checks the digest, stages the data, and checks validation counts. Publication
requires an explicit flag and uses the existing atomic loader. The archive
lock serializes updates sharing an archive directory. PostgreSQL serializes
publication and an already active digest reuses its ETL run. The job reports a
full archive so the operator can review retention. [NCBI release cycle](https://www.ncbi.nlm.nih.gov/clinvar/docs/release_cycle/)

The default rejection budget comes from the configured GRCh38 fraction. An
operator can record a reviewed rejection count in the manifest for a specific
checksum. Publication requires both the rejection ceiling and the minimum
retained row count to pass.

The API shows the active dataset and recent published snapshots, with an
archive presence flag. Archive bytes are re-verified at restore. A question
may include an expected checksum to detect a changed active dataset.

---

## ADR-011 · Pinned model evaluations

The live evaluator validates the suite's checksum against the active dataset
before inference and checks it again inside each query transaction. It records
the actual model digest, effective prompt hash, ETL run, software versions,
and results. Release-specific expected answers belong in a separate suite.
CI uses fixed answers and a stub model to verify software behavior. The live
run measures real model accuracy.

For exact clinical-significance questions, Gemma receives an explicit
instruction to preserve full label strings. The pinned benchmark still
observed `Uncertain` in place of `Uncertain significance` in an equality
filter. The reviewed two-label lookup binds full canonical labels and
returns distinct gene symbols in alphabetical order. Both this template
and its reference SQL use exact equality on the stored labels.

The reviewed gene-and-code count binds the normalized code as a parameter
and filters the numeric `clin_sig_simple` column. The live evaluator still
sends this question to Gemma so model mistakes remain visible.
