import polars as pl

# The mapping from NCBI raw column names to PostgreSQL column names

COLUMN_MAPPING = {
    "#AlleleID": "allele_id",
    "VariationID": "variation_id",
    "Type": "variant_type",
    "Name": "variant_name",
    "GeneSymbol": "gene_symbol",
    "HGNC_ID": "hgnc_id",
    "ClinicalSignificance": "clinical_significance",
    "ClinSigSimple": "clin_sig_simple",
    "LastEvaluated": "last_evaluated",
    "PhenotypeIDS": "phenotype_ids",
    "PhenotypeList": "phenotype_list",
    "Assembly": "assembly",
    "Chromosome": "chromosome",
    "Start": "start_pos",
    "Stop": "stop_pos",
    "ReviewStatus": "review_status",
}


def clean_variants(df: pl.DataFrame) -> pl.DataFrame:
    """Transforms raw ClinVar records into cleaned, database-ready rows."""

    # Filter strictly to GRCh38
    df_clean = df.filter(pl.col("Assembly") == "GRCh38")


    # Select only the columns we care about and rename them
    df_clean=df_clean.select(list(COLUMN_MAPPING.keys())).rename(COLUMN_MAPPING)

    # Replace '-' with NULL in all string columns

    df_clean=df_clean.with_columns(pl.when(pl.col(pl.String)=="-")
                                            .then(None)
                                            .otherwise(pl.col(pl.String))
                                            .name.keep())



    # Parse "last_evaluated" into a real Date (e.g., 'Dec 25, 2026' -> 2026-12-25)
    df_clean = df_clean.with_columns(
        pl.col("last_evaluated").str.to_date("%b %d, %Y", strict=False)
    )
    return df_clean
