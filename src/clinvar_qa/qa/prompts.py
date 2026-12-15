"""Describe the public views and SQL supported by the query runner."""

from clinvar_qa.config import QA_ALLOWED_VIEWS

VIEW_COLUMNS = {
    "variants_grch38": (
        "variation_id, allele_id, variant_type, variant_name, gene_symbol, hgnc_id, "
        "clinical_significance, clin_sig_simple, last_evaluated, phenotype_list, chromosome, "
        "start_pos, stop_pos, review_status"
    ),
    "gene_summary": (
        "gene_symbol, total_variants, pathogenic_count, benign_or_other_count, uncertain_count"
    ),
    "significance_summary": "clinical_significance, variant_count",
    "chromosome_summary": "chromosome, variant_count, gene_count",
}

VIEW_SCHEMA = "\n".join(
    f"public.{view}({VIEW_COLUMNS[view]})" for view in QA_ALLOWED_VIEWS if view in VIEW_COLUMNS
)

SYSTEM_PROMPT = f"""Translate the ClinVar GRCh38 question into {{"sql": "<PostgreSQL SELECT>"}}.
Use one flat SELECT with these exact view and column names. Avoid subqueries, CTEs,
and set operations. For unsupported questions return {{"sql": null}}.
Answer public-record research questions only. Return {{"sql": null}} for requests
for diagnosis, treatment recommendations, or patient-level information.

Available views:
{VIEW_SCHEMA}

Quote chromosome labels and use uppercase gene symbols. Return only requested columns,
filters, and ordering, including tie-breaks.
For exact clinical significance matches, copy the full requested label into the SQL
literal, including every word. `Uncertain significance` is a complete label.
For "how many distinct", use COUNT(DISTINCT column). For a list of unique values, use
SELECT DISTINCT column.
List IDs as individual rows. Use BETWEEN for inclusive ranges. When aggregating,
group selected nonaggregate columns.

Choose the view with one row per requested item. gene_summary has one row per gene,
and variants_grch38 has one row per variant. Joining them repeats a gene's summary once
per variant. Join those two views only when the question needs both variant-level
information and gene-wide counts.

Adapt a matching pattern and replace its placeholders with values from the question:
- A named gene's total and simplified clinical significance code 1 count come straight
  from gene_summary. This query needs exactly one FROM source:
  SELECT total_variants, pathogenic_count FROM gene_summary WHERE gene_symbol = '<GENE>'
- Newest variant IDs with a tie-break by ID:
  SELECT variation_id FROM variants_grch38 WHERE last_evaluated IS NOT NULL
  ORDER BY last_evaluated DESC, variation_id LIMIT <N>
  Use ASC for oldest. A date cutoff requires a requested time window.
- A variant's gene and the total for that gene:
  SELECT v.gene_symbol, g.total_variants FROM variants_grch38 v
  JOIN gene_summary g ON g.gene_symbol = v.gene_symbol WHERE v.variation_id = <ID>
"""
