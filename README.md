# ClinVar QA

Ask questions about public ClinVar GRCh38 variant records from the terminal.
The Python loader cleans a sample TSV into PostgreSQL. Ollama generates SQL
using the approved views, and the query runner checks the statement before
executing it as `clinvar_readonly`. The default limit is 500 result rows and
the statement timeout is five seconds.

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
clinvar-qa ask 'How many loaded variants are associated with either WDR35 or AP5Z1?'
clinvar-qa ask 'How many variants are on chromosome 2?'
```

The gene summary returns the total and the count with simplified clinical
significance code 1. On the fixture, WDR35 returns one row with **4** in each
column. Use the gene symbol as spelled in ClinVar. Templates bind the gene or
chromosome as a parameter and run through the same read-only checks.

Other questions go to Ollama. For example, ask `How many distinct gene symbols
appear among the GRCh38 variants?` to see model-generated SQL. The model and
default Ollama URL are configured in [settings.yaml](config/settings.yaml).
Set `OLLAMA_HOST` if Ollama is running at a different address.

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

## Tests and evaluation

Use the project terminal where you exported `DATABASE_URL_READONLY` in the
sample setup. The first model response may take longer while Ollama loads Gemma.

```bash
CLINVAR_TEST_DATABASE_URL=postgresql://clinvar_admin:changeme@127.0.0.1:5432/clinvar \
  CLINVAR_TEST_DATABASE_URL_READONLY="$DATABASE_URL_READONLY" make test
python eval/run_eval.py --limit 5
python eval/run_eval.py
```

Use `--limit 5` for the original smoke test, or run without a limit to evaluate
all 40 questions. The live evaluation sends each question to Ollama, including
questions that the CLI can answer with a template. It executes
the generated SQL through the read-only runner, and compares the returned rows
with the expected answers. It exits with an error if any answer differs.
Use `--case <id>` to rerun an individual question by its ID in the question set.
Repeat `--case` to select several questions.

The [question set](eval/questions.yaml) records the sample fixture's SHA-256
and includes reference SQL for each expected answer. GitHub Actions runs the
reference queries against PostgreSQL 16 with the sample loaded. The questions
cover counts, filters, empty results, lookups, sorting, grouping, and a join.
Use the sample for these scores because a full release has different answers.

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

The December 12, 2026 smoke test passed all five questions with `gemma3:4b`
on Ollama 0.40.21 and PostgreSQL 16.16.
[Smoke test output](eval/results/2026-12-12-gemma3-4b.txt)

## Enable query logging

The CLI and live evaluator can record the question, model, SQL, outcome,
result row count, and elapsed time for each attempt. The model field reads
`template` for built-in lookups. Elapsed time covers SQL generation when used
and database execution. A count query that returns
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
  'SELECT q.question, q.status, q.result_row_count, q.etl_run_id, r.release_id, r.file_sha256
   FROM public.query_log AS q LEFT JOIN public.etl_runs AS r ON r.run_id = q.etl_run_id
   ORDER BY q.query_id DESC LIMIT 10'
```

The logger has insert permission on the log's application columns. Generated
SQL is restricted to the approved views. Older log rows, failed attempts, and
queries on an empty database have a missing ETL run ID. If a log write fails,
the app reports a warning and preserves the question's result or error.

See the [data dictionary](docs/data_dictionary.md) and
[architecture decisions](docs/decisions.md) for the schema, provenance, and
read-only query design.
