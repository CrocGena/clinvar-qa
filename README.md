# ClinVar QA

Ask questions about public ClinVar GRCh38 variant records from the terminal or
a local research workspace.
The Python loader cleans a sample TSV into PostgreSQL. Ollama generates SQL
using the approved views, and the query runner checks the statement before
executing it as `clinvar_readonly`. The default limit is 500 result rows and
the statement timeout is five seconds.

**Research use only.** Results describe public ClinVar records. This tool
provides no diagnosis or treatment advice. Keep patient-level data and
credentials out of questions.

## Run the sample demo

Install Python 3.12, Docker with Compose, and [Ollama](https://ollama.com/download).
Start Ollama in the same environment as the CLI. If you use WSL, run
`ollama serve` in a second WSL terminal. Use a fresh local database for the
demo because `make ingest` replaces the contents of the `variants` table
with the sample fixture.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'

docker compose up -d --wait db
export DATABASE_URL_READONLY=postgresql://clinvar_readonly:readonly_changeme@127.0.0.1:5432/clinvar
make ingest

ollama pull gemma3:4b
clinvar-qa ask 'How many GRCh38 variants are on chromosome 7?'
```

The CLI displays the SQL followed by the result. The sample contains **2
variants on chromosome 7** and **25 GRCh38 variants** in total.

The CLI uses reviewed SQL templates for common lookups such as these.

```bash
clinvar-qa ask 'Gene summary for WDR35'
clinvar-qa ask 'How many variants are associated with the HFE gene?'
clinvar-qa ask 'How many HFE variants have a simplified clinical significance code of zero?'
clinvar-qa ask 'How many loaded variants are associated with either WDR35 or AP5Z1?'
clinvar-qa ask 'How many variants are on chromosome 2?'
```

The gene summary returns the total and the count with simplified clinical
significance code 1. On the fixture, WDR35 returns one row with **4** in each
column. Use the gene symbol as spelled in ClinVar. Templates bind the gene or
chromosome as a parameter and run through the same read-only checks. The
numeric-code template matches the `clin_sig_simple` column and binds the code
as a parameter. HFE has **3** variants with code 0 on the fixture.

Other questions go to Ollama. For example, ask `How many distinct gene symbols
appear among the GRCh38 variants?` to see model-generated SQL. The model and
default Ollama URL are configured in [settings.yaml](config/settings.yaml).
Set `OLLAMA_HOST` if Ollama is running at a different address.

## Run the team workspace

Activate the project's Python 3.12 environment and install the optional web
dependencies.

```bash
python -m pip install -e '.[dev,web]'
```

Fresh PostgreSQL volumes apply the numbered SQL files automatically. For an
existing database with migrations 001–006, apply 007 and 008 in order.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/007_snapshot_catalogue.sql &&
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/008_team_access.sql

docker compose exec db psql -U clinvar_admin -d clinvar
```

Set strong passwords interactively for the service roles you use. Update
their connection strings in your local environment.

```text
\password clinvar_readonly
\password clinvar_team
\password clinvar_query_logger
\q
```

Use the [environment template](.env.example) to export `DATABASE_URL_READONLY`,
`DATABASE_URL_TEAM`, and optionally `DATABASE_URL_QUERY_LOG`. Use the same
database for all three. Create team users separately through the operator's
`DATABASE_URL` connection. The command displays each token once.
Transfer it to the member through your team's secret-sharing channel.

```bash
python -m clinvar_qa.team create-user alice
python -m clinvar_qa.team create-user team-lead --role administrator
env -u DATABASE_URL python -m uvicorn clinvar_qa.web:app \
  --host 127.0.0.1 --port 8000 --no-access-log
```

Open `http://127.0.0.1:8000` and enter a team token. Researchers can view their
own history. Application administrators can view team history. PostgreSQL
administrator access is separate. Use `python -m clinvar_qa.team rotate-token alice`
or `python -m clinvar_qa.team revoke-token alice` to replace or disable a token.
The browser holds the token for the current page session.

Run the workspace on loopback for local use. A team deployment needs HTTPS,
restricted network access, service credentials managed outside the web
process's source files, and operational review. The development database
passwords are sample defaults. [OWASP REST security guidance](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html)

## Lab integration API

Use `GET /api/v1/openapi.json` for the versioned schema. The health endpoint
checks the active dataset's database readiness. Questions, identity, history,
and snapshots require a bearer token in the `Authorization` header.
Question requests have an 8 KiB body limit. Documented API errors return a
JSON object with a text `detail` field.

```bash
curl -fsS http://127.0.0.1:8000/api/v1/health
read -rs CLINVAR_TEAM_TOKEN
printf 'header = "Authorization: Bearer %s"\n' "$CLINVAR_TEAM_TOKEN" |
  curl -fsS --config - http://127.0.0.1:8000/api/v1/questions \
    -H 'Content-Type: application/json' --data '{"question":"Gene summary for WDR35"}' \
    -o answer.json
unset CLINVAR_TEAM_TOKEN
```

The answer includes columns and rows, SQL and bound parameters, template or
model source, and the dataset run ID, release ID, and checksum when available.
The workspace also downloads the current response as JSON. Pass
`snapshot_sha256` in a question request to pin the query to a displayed
snapshot. A changed active checksum produces HTTP 409. GET
`/api/v1/history?limit=25&before=123` pages authorized history by query ID.
GET `/api/v1/snapshots` lists the active snapshot and recent published runs,
including whether each compressed archive is present on the server.
The bundled sample loads without a release ID. The workspace labels it as a
sample fixture alongside its ETL run.

A future lab integration can use the JSON API or implement the
[`ResearchAdapter`](src/clinvar_qa/adapter.py) interface. The local adapter uses
the shared read-only query path. Keep application credentials and
patient-level inputs outside the integration.

## Verify a local ClinVar release

Use the expected SHA-256 from a trusted source for the exact compressed file.
The command checks the file and prints the verified digest.

```bash
python -m clinvar_qa.load --verify data/raw/variant_summary.txt.gz --sha256 '<expected-sha256>'
```

## Load a verified ClinVar release

For a database created before release ingestion, apply the schema update once
before loading the sample or a release.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/004_release_ingest.sql
```

Run the import against the database you want to update. The loader verifies
the compressed file, streams GRCh38 rows into a temporary staging table, and
publishes the new rows and their ETL record in one transaction.

```bash
python -m clinvar_qa.load \
  --load-release data/raw/variant_summary.txt.gz \
  --sha256 '<expected-sha256>' \
  --release-id snapshot-2026-11-21 \
  --source-url https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz
```

The import reports source rows, GRCh38 rows, rows rejected by validation, and
duplicate Variation IDs. It retains the first valid placement in source order
for each Variation ID. Use a fixture database for the sample evaluation below.
[Full-release trial results](data/README.md#full-release-trial)

## Check and publish a release

Keep an operator-approved JSON manifest outside version control. Use an
immutable NCBI archive URL where available. Obtain the expected SHA-256 from
your trusted release review or artifact registry for the exact compressed
file. NCBI lists MD5 sidecars for the current TSV files. Use the reviewed
SHA-256 as the job's trust anchor. [NCBI TSV archives](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/archive/) · [NCBI download directory](https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/)

Set `release_id`, `source_url`, `sha256`, and `min_loaded_rows` in the
manifest. For example, an operator might use a dated release ID, the matching
NCBI archive URL, its reviewed 64-character lowercase SHA-256, and the minimum
expected GRCh38 row count. The job bounds downloads, verifies the checksum,
validates rows, and stages the candidate. A rejected update leaves the live
dataset queryable.

```bash
python -m clinvar_qa.update --manifest /path/to/approved-release.json
python -m clinvar_qa.update --manifest /path/to/approved-release.json --publish
```

Run the first command on a scheduler such as cron with explicit paths, an
ETL-only `DATABASE_URL`, and a private archive directory. It stages and
archives the candidate. Run the second command after review to publish the
validated rows transactionally. A repeat with the active checksum reuses its
ETL run. Configure the archive directory with `CLINVAR_SNAPSHOT_DIR` and
the archive count, download limit, and rejection threshold in
[settings.yaml](config/settings.yaml). The job runs on Unix or WSL and
refuses new archives when the directory reaches its cap.

### Choose a snapshot for research or evaluation

Each database serves one active release. Historical ETL records remain visible
and indicate whether a restorable compressed file is present. To query a
historical release, initialize a separate database with the SQL migrations,
point the ETL connection at that database, then publish the desired manifest
there. The update job re-verifies a retained file before restoring it. Set
`DATABASE_URL_READONLY` to the separate database for evaluation. This keeps
the team's active release available while historical evaluation runs.

## Tests and evaluation

Use the project terminal where you exported `DATABASE_URL_READONLY` in the
sample setup. The first model response may take longer while Ollama loads Gemma.

```bash
CLINVAR_TEST_DATABASE_URL=postgresql://clinvar_admin:changeme@127.0.0.1:5432/clinvar \
  CLINVAR_TEST_DATABASE_URL_READONLY="$DATABASE_URL_READONLY" \
  CLINVAR_TEST_DATABASE_URL_QUERY_LOG="$DATABASE_URL_QUERY_LOG" \
  CLINVAR_TEST_DATABASE_URL_TEAM="$DATABASE_URL_TEAM" make test
python eval/run_eval.py --limit 5
python eval/run_eval.py
```

Run `make lint` for the static checks. Use a disposable fixture database for
the integration tests and export the logging and team connections to include
those tests.

Use `--limit 5` for the original smoke test, or run without a limit to evaluate
all 40 questions. The live evaluation sends each question to Ollama, including
questions that the CLI can answer with a template. It executes
the generated SQL through the read-only runner, and compares the returned rows
with the expected answers. It exits with an error if any answer differs.
Use `--case <id>` to rerun an individual question by its ID in the question set.
Repeat `--case` to select several questions.

The [question set](eval/questions.yaml) records the sample fixture's SHA-256
and includes reference SQL for each expected answer. GitHub Actions runs the
reference queries against PostgreSQL 16 with the sample loaded. Those tests
verify fixture answers and application behavior. The live evaluator measures
the model by running its generated SQL and comparing the resulting rows. The questions
cover counts, filters, empty results, lookups, sorting, grouping, and a join.
Use the sample for these scores because a full release has different answers.

The evaluator checks the expected snapshot before inference and during each
query. The report records the ETL run, fixture or release checksum, effective
prompt hash, model digest, software versions, and answers. Use
`--model-digest <digest>` to require the same model for a comparison.
For a release-specific run, provide `--suite /path/to/suite.yaml` with
`dataset_sha256` and the selected case IDs, questions, and reviewed expected
rows for that release. Capture output with `tee` and enable shell
`pipefail` when the exit status matters.

On December 13, 2026, the full live run scored **35/40 (87.5%)** with
`gemma3:4b` on Ollama 0.40.21 and PostgreSQL 16.16. One request timed out,
PostgreSQL rejected one generated query, and three queries returned different
rows from the expected answers.
[Full evaluation output](eval/results/2026-12-13-gemma3-4b-full.txt)

On December 14, 2026, a first retest of those five misses scored **4/5** on
the same fixture. Gemma still repeated the WDR35 summary
row. The CLI's parameterized templates returned one WDR35 summary row
and counted six variants across WDR35 and AP5Z1.
[Five-case retest output](eval/results/2026-12-14-gemma3-4b-five-case-retest.txt)

A follow-up explained that `gene_summary` has one row per gene and that
joining to `variants_grch38` repeats that row for each variant. With that
prompt, Gemma answered **2/2** in a model-only retest. It returned one WDR35
summary row and still returned the gene-wide count for Variation ID 24.
[Gene-summary retest output](eval/results/2026-12-14-gemma3-4b-gene-summary-retest.txt)

A full rerun on December 14, 2026 scored **39/40 (97.5%)** with the updated
prompt, the same model digest, and the same fixture checksum. All five
original misses passed. The one new miss used `Uncertain` as an exact
clinical significance label where the question specified
`Uncertain significance`.
[Full rerun and baseline comparison](eval/results/2026-12-14-gemma3-4b-full-retest.txt)

The team workspace's pinned live run on December 14, 2026 scored **38/40
(95%)** on the same 25-row fixture and Gemma digest. The prompt's instruction
to preserve full clinical-significance labels did not resolve the
`Uncertain significance` abbreviation. Gemma also used a text label for
the numeric HFE code-zero question. Two reviewed templates now answer these
lookups through the CLI and web service. They return `HFE` and `ZNF592`
for the exact-label question and 3 for the HFE code-zero count.
[Pinned live evaluation report](eval/results/2026-12-14-gemma3-4b-team-fixture.txt)

The December 12, 2026 smoke test passed all five questions with `gemma3:4b`
on Ollama 0.40.21 and PostgreSQL 16.16.
[Smoke test output](eval/results/2026-12-12-gemma3-4b.txt)

## Enable query logging

The CLI, web service, and live evaluator can record the model or template,
outcome, result row count, and elapsed time. The web service also attaches the
authenticated user. New entries omit question text, SQL, parameter values, and
credentials. The model field reads `template` for built-in lookups. Elapsed
time covers SQL generation when used and database execution. A count query that returns
`[[2]]` contributes one result row to the log. When the query succeeds against
a loaded snapshot, the log links to the ETL run that supplied its data. That
run identifies the release or fixture by its SHA-256.

On an existing Docker database, apply the logging migrations. A fresh database
applies them when Docker initializes the volume.

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/005_query_log.sql
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/006_query_log_provenance.sql
docker compose exec db psql -U clinvar_admin -d clinvar
```

In the interactive database terminal, set a password for the logging role.

```text
\password clinvar_query_logger
\q
```

In the project terminal, set the logging connection and ask a question.
Use the same database for the read-only and logging connections.
Replace `your_password` with the URL-encoded password you chose. If the CLI
runs in Compose, use `db` as the hostname.

```bash
export DATABASE_URL_QUERY_LOG='postgresql://clinvar_query_logger:your_password@127.0.0.1:5432/clinvar'
clinvar-qa ask 'How many GRCh38 variants are on chromosome 7?'
docker compose exec db psql -U clinvar_admin -d clinvar -c \
  'SELECT q.query_id, q.status, q.result_row_count, q.etl_run_id, r.release_id, r.file_sha256
   FROM public.query_log AS q LEFT JOIN public.etl_runs AS r ON r.run_id = q.etl_run_id
   ORDER BY q.query_id DESC LIMIT 10'
```

The logger has insert permission on the log's application columns. Generated
SQL is restricted to the approved views. Older log rows, failed attempts, and
queries on an empty database have a missing ETL run ID. If a log write fails,
the app reports a warning and preserves the question's result or error.

The suggested query-log retention is **30 days**. Preview eligible entries
with `python -m clinvar_qa.team prune-history` using the operator connection.
Schedule the command with `--apply` after approving the retention policy.
Keep database backups, historic log access, and any reverse proxy logs under
the same privacy policy. The team history endpoint reads attributed metadata
only. Privileged operators can review legacy rows through PostgreSQL.

See the [data dictionary](docs/data_dictionary.md) and
[architecture decisions](docs/decisions.md) for the schema, provenance, and
read-only query design.
