"""Parameterized SQL for questions with an unambiguous supported form."""

import re

_GENE_SYMBOL = r"[A-Z0-9][A-Z0-9-]*"
_VARIANT_PREFIX = r"(?:(?:GRCh38|loaded) )?"

_GENE_SUMMARY = (
    "SELECT total_variants, pathogenic_count FROM public.gene_summary WHERE gene_symbol = %s"
)

_TEMPLATES = (
    (rf"gene summary for ({_GENE_SYMBOL})", _GENE_SUMMARY),
    (
        rf"for ({_GENE_SYMBOL}), return the total variant count and the count with "
        r"simplified clinical significance code 1(?:, in that order)?",
        _GENE_SUMMARY,
    ),
    (
        rf"how many {_VARIANT_PREFIX}variants are associated with (?:the )?"
        rf"({_GENE_SYMBOL})(?: gene)?",
        "SELECT COUNT(*) AS variant_count FROM public.variants_grch38 WHERE gene_symbol = %s",
    ),
    (
        rf"how many {_VARIANT_PREFIX}variants are associated with (?:either )?"
        rf"({_GENE_SYMBOL}) or ({_GENE_SYMBOL})",
        "SELECT COUNT(*) AS variant_count FROM public.variants_grch38 "
        "WHERE gene_symbol IN (%s, %s)",
    ),
    (
        rf"how many {_VARIANT_PREFIX}variants are on chromosome (1[0-9]|2[0-2]|[1-9]|X|Y|MT)",
        "SELECT COUNT(*) AS variant_count FROM public.variants_grch38 WHERE chromosome = UPPER(%s)",
    ),
)


def match_query_template(question: str) -> tuple[str, tuple[str, ...]] | None:
    """Match the whole question so additional filters go through the free-form path."""
    normalized = " ".join(question.split())
    for pattern, sql in _TEMPLATES:
        match = re.fullmatch(rf"{pattern}[?.]?", normalized, flags=re.IGNORECASE | re.ASCII)
        if match:
            return sql, match.groups()
    return None
