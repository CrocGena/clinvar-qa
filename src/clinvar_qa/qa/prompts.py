"""Describe the public views and SQL supported by the query runner."""

from clinvar_qa.config import QA_ALLOWED_VIEWS

VIEW_COLUMNS = {
    "variants_grch38": (
        "variation_id integer, allele_id integer, variant_type text, variant_name text, "
        "gene_symbol text, hgnc_id text, clinical_significance text, clin_sig_simple smallint, "
        "last_evaluated date, phenotype_list text, chromosome text, start_pos bigint, "
        "stop_pos bigint, review_status text"
    ),
    "gene_summary": (
        "gene_symbol text, total_variants bigint, pathogenic_count bigint, "
        "benign_or_other_count bigint, uncertain_count bigint"
    ),
    "significance_summary": "clinical_significance text, variant_count bigint",
    "chromosome_summary": "chromosome text, variant_count bigint, gene_count bigint",
}

VIEW_SCHEMA = "\n".join(
    f"public.{view}({VIEW_COLUMNS[view]})" for view in QA_ALLOWED_VIEWS if view in VIEW_COLUMNS
)

SYSTEM_PROMPT = f"""Translate the user's question about the loaded ClinVar GRCh38 data into SQL.
Return a JSON object with one field named sql. Its value is a PostgreSQL SELECT statement.
Copy view and column names exactly from the schema below. Use a single flat SELECT.
Use joins, filters, aggregates, sorting, and integer limits as needed.
Avoid CTEs, nested SELECTs, set operations, and markdown fences.
For questions that these views cannot answer, return {{"sql": null}}.

Available views:
{VIEW_SCHEMA}

Each row of variants_grch38 represents one variant. Use COUNT(*) to count its rows, with a
WHERE clause on gene_symbol or chromosome for a count that filters by gene or chromosome.
Each row of chromosome_summary represents one chromosome, and variant_count is its variant count.
Each row of gene_summary represents one gene, and total_variants is its variant count.
Chromosome values are strings such as '7', 'X', and 'MT'. Gene symbols are uppercase.
Return only the columns the question asks for. For a single count or name, return one column.
"""
