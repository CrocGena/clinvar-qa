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

## Tests and evaluation

```bash
CLINVAR_TEST_DATABASE_URL_READONLY="$DATABASE_URL_READONLY" make test
python eval/run_eval.py
```

GitHub Actions runs the CLI tests with a stubbed Ollama response and the database
tests against PostgreSQL 16. The local evaluation calls Ollama for five
[questions with expected answers](eval/questions.yaml), checks the actual SQL
results, and exits with an error if any answer differs.

The December 12, 2026 run passed all five fixture questions with `gemma3:4b`
on Ollama 0.40.21 and PostgreSQL 16.16. The automated suite passed 27 tests.

See the [data dictionary](docs/data_dictionary.md) and
[architecture decisions](docs/decisions.md) for the schema, provenance, and
read-only query design.
