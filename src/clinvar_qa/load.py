import psycopg
import polars as pl

DB_URL = "postgresql://clinvar_admin:changeme@localhost:5432/clinvar"


def load_to_postgres(df: pl.DataFrame):

    # Open the connection
    conn = psycopg.connect(DB_URL)

    # Record this run in etl_runs and get the run_id
    cur = conn.execute(
        """
        INSERT INTO etl_runs (source_url, file_sha256, downloaded_at, row_count)
        VALUES (%s, %s, NOW(), %s)
        RETURNING run_id;
        """,
        ("variant_summary.txt.gz", "dcaceeef33ac", len(df)),
    )
    run_id = cur.fetchone()[0]

    # Add the run_id number to each row in our DataFrame
    df = df.with_columns(pl.lit(run_id).alias("etl_run_id"))

    # Write the rows into the variants table using a normal for-loop
    with conn.cursor() as cur:
         # Empty previous data so we can reload freshly without duplicate key errors
        cur.execute("TRUNCATE TABLE variants CASCADE;")
        columns = ", ".join(df.columns)
        with cur.copy(f"COPY variants ({columns}) FROM STDIN") as copy:
            for row in df.iter_rows():
                copy.write_row(row)

    # Save changes and close
    conn.commit()
    conn.close()

    print(f"Successfully loaded {len(df)} rows into PostgreSQL.")




if __name__ == "__main__":
    from clinvar_qa.clean import clean_variants

    print("Reading raw sample variants...")
    raw_df = pl.read_csv("tests/fixtures/sample_variants.tsv", separator="\t")

    print("Cleaning and filtering to GRCh38...")
    cleaned_df = clean_variants(raw_df)

    print("Loading into PostgreSQL...")
    load_to_postgres(cleaned_df)