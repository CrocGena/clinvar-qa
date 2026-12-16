# ClinVar QA

Ask questions about public ClinVar GRCh38 variants from a browser or terminal.
The browser shows the result, the executed SQL, and the dataset checksum. You
can download the result as JSON.

Common lookups use parameterized SQL. Other questions use Gemma through local
Ollama. PostgreSQL runs the validated queries through read-only views.

For research use only. Keep patient data and credentials out of questions.

## Run the sample demo

You need Python 3.12 and Docker Compose. Use a disposable database because
`make ingest` replaces its active variants with the 25-row sample.

Copy [.env.example](.env.example) to `.env` and load your connection settings.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,web]'

set -a
source .env
set +a
docker compose up -d --wait db
make ingest
clinvar-qa ask 'Gene summary for WDR35'
```

On the sample, WDR35 returns `[[4, 4]]` for the total variant count and the
count with simplified significance code 1.

For free-form questions, start [Ollama](https://ollama.com/download) in the
same environment and run `ollama pull gemma3:4b`. Try asking
“How many distinct gene symbols appear among the GRCh38 variants?”

## Run the team workspace

A fresh database applies the SQL files on startup.

<details>
<summary>Upgrade a database that already has migrations 001–006</summary>

```bash
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/007_snapshot_catalogue.sql &&
docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clinvar_admin -d clinvar \
  < sql/008_team_access.sql
```

</details>

Open PostgreSQL with `docker compose exec db psql -U clinvar_admin -d clinvar`.
Use `\password clinvar_team` to set the web role’s password. For query history,
also set a password with `\password clinvar_query_logger`. Update
`DATABASE_URL_TEAM` and the optional `DATABASE_URL_QUERY_LOG` in your local
`.env` using URL-encoded passwords. [Environment template](.env.example)

```bash
set -a
source .env
set +a
python -m clinvar_qa.team create-user alice
env -u DATABASE_URL python -m uvicorn clinvar_qa.web:app \
  --host 127.0.0.1 --port 8000 --no-access-log
```

Open [the workspace](http://127.0.0.1:8000/) and sign in with the token printed
by `create-user`. Researchers see their own query history. Administrators
created with `--role administrator` can see team history.

## Lab integration API

See `/api/v1/openapi.json` for the API schema. Send a team token with question,
history, and snapshot requests.

```bash
read -rs CLINVAR_TEAM_TOKEN
printf 'header = "Authorization: Bearer %s"\n' "$CLINVAR_TEAM_TOKEN" |
  curl -fsS --config - http://127.0.0.1:8000/api/v1/questions \
    -H 'Content-Type: application/json' --data '{"question":"Gene summary for WDR35"}'
unset CLINVAR_TEAM_TOKEN
```

Include `snapshot_sha256` in a request when you need to query a specific
active snapshot.

## Check and publish a release

Set `DATABASE_URL` to the database used for loading releases and
`CLINVAR_SNAPSHOT_DIR` to the archive directory. An approved JSON manifest
contains `release_id`, `source_url`, `sha256`, and `min_loaded_rows`. Get the
expected SHA-256 from a trusted source for the exact compressed file.

```bash
python -m clinvar_qa.update --manifest /path/to/approved-release.json
python -m clinvar_qa.update --manifest /path/to/approved-release.json --publish
```

The first command verifies and stages the release. Run the second after
reviewing the counts. The default rejection limit is 5% of GRCh38 rows. A
manifest can specify `max_rejected_rows` for a release with reviewed
exclusions. Restore an older archive in a separate database to query it.

## Tests and evaluation

The [full-release rehearsal](data/README.md#full-updater-rehearsal) loaded
**4,398,313 GRCh38 variants**. On the [25-row fixture](eval/questions.yaml),
Gemma answered **38 of 40 questions** in the live evaluation. The report
includes the two misses and the checksums needed to reproduce the run.
[Evaluation report](eval/results/2026-12-14-gemma3-4b-team-fixture.txt)

```bash
make lint
CLINVAR_TEST_DATABASE_URL="$DATABASE_URL" \
  CLINVAR_TEST_DATABASE_URL_READONLY="$DATABASE_URL_READONLY" \
  CLINVAR_TEST_DATABASE_URL_QUERY_LOG="$DATABASE_URL_QUERY_LOG" \
  CLINVAR_TEST_DATABASE_URL_TEAM="$DATABASE_URL_TEAM" make test
python eval/run_eval.py
```

Run the tests and evaluation against the sample database. The live evaluation
requires Ollama. See the [architecture decisions](docs/decisions.md) and
[data dictionary](docs/data_dictionary.md) for implementation details.

## License

The project source code is available under the [MIT License](LICENSE).
