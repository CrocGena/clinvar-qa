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

The CLI displays the generated SQL followed by the result. The sample contains
**2 variants on chromosome 7** and **25 GRCh38 variants** in total. The model
and default Ollama URL are configured in [settings.yaml](config/settings.yaml).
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
python eval/run_eval.py
```

GitHub Actions runs the CLI tests with a stubbed Ollama response and the database
tests against PostgreSQL 16. The local evaluation calls Ollama for five
[questions with expected answers](eval/questions.yaml), checks the actual SQL
results, and exits with an error if any answer differs.

The December 12, 2026 run passed all five fixture questions with `gemma3:4b`
on Ollama 0.40.21 and PostgreSQL 16.16. The automated suite passed 27 tests.
[Live evaluation output](eval/results/2026-12-12-gemma3-4b.txt)

See the [data dictionary](docs/data_dictionary.md) and
[architecture decisions](docs/decisions.md) for the schema, provenance, and
read-only query design.
