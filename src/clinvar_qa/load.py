import polars as pl
import psycopg

from clinvar_qa.config import DB_URL, SHA256, SOURCE_URL


def record_etl_run(conn,row_count:int)->int:
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO etl_runs (source_url, file_sha256, downloaded_at, row_count)
            VALUES (%s, %s, NOW(), %s)
            RETURNING run_id;
            """,
            (SOURCE_URL, SHA256, row_count),
        )
        return cursor.fetchone()[0]
   


def bulk_copy_variants(conn, df: pl.DataFrame) -> None:
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE variants CASCADE;")
        columns = ", ".join(df.columns)
        with cur.copy(f"COPY variants ({columns}) FROM STDIN") as copy:
            for row in df.iter_rows():
                copy.write_row(row)


def load_to_postgres(df: pl.DataFrame) -> None:
    with psycopg.connect(DB_URL) as conn:
        run_id=record_etl_run(conn,len(df))
        df= df.with_columns(pl.lit(run_id).alias("etl_run_id"))
        bulk_copy_variants(conn, df)
        
    print(f"Loaded {len(df)} rows (run_id={run_id})")





if __name__ == "__main__":
    from clinvar_qa.clean import clean_variants

    print("Reading raw sample variants...")
    raw_df = pl.read_csv("tests/fixtures/sample_variants.tsv", separator="\t")

    print("Cleaning and filtering to GRCh38...")
    cleaned_df = clean_variants(raw_df)

    print("Loading into PostgreSQL...")
    load_to_postgres(cleaned_df)