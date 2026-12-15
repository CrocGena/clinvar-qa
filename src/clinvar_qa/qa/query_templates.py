"""Parameterized SQL for questions with an unambiguous supported form."""

import re

_GENE_SYMBOL = r"[A-Z0-9][A-Z0-9-]*"
_VARIANT_PREFIX = r"(?:(?:GRCh38|loaded) )?"

_CANONICAL_LABELS = {
    label.lower(): label
    for label in (
        "Benign", "Likely benign", "Uncertain significance", "Likely pathogenic", "Pathogenic"
    )
}
_LABEL_PATTERN = "|".join(map(re.escape, _CANONICAL_LABELS))
_GENES_BY_LABEL_QUESTION = re.compile(
    rf"which genes have a variant labeled exactly ({_LABEL_PATTERN}) or ({_LABEL_PATTERN})[?.]?"
    r"(?: return distinct gene symbols in alphabetical order[?.]?)?",
    flags=re.IGNORECASE | re.ASCII,
)
_GENES_BY_LABEL = (
    "SELECT DISTINCT gene_symbol FROM public.variants_grch38 "
    "WHERE clinical_significance IN (%s, %s) AND gene_symbol IS NOT NULL "
    "ORDER BY gene_symbol"
)

_GENE_CODE_QUESTION = re.compile(
    rf"how many {_VARIANT_PREFIX}({_GENE_SYMBOL}) variants have a simplified "
    r"clinical significance code (?:of )?(minus one|zero|one|-1|0|1)[?.]?",
    flags=re.IGNORECASE | re.ASCII,
)
_CODE_NUMBERS = {"minus one": "-1", "zero": "0", "one": "1"}
_GENE_CODE_COUNT = (
    "SELECT COUNT(*) AS variant_count FROM public.variants_grch38 "
    "WHERE gene_symbol = %s AND clin_sig_simple = %s"
)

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
    if label_match := _GENES_BY_LABEL_QUESTION.fullmatch(normalized):
        first, second = label_match.groups()
        return _GENES_BY_LABEL, (
            _CANONICAL_LABELS[first.lower()], _CANONICAL_LABELS[second.lower()]
        )
    if code_match := _GENE_CODE_QUESTION.fullmatch(normalized):
        gene, code = code_match.groups()
        return _GENE_CODE_COUNT, (gene, _CODE_NUMBERS.get(code.lower(), code))
    for pattern, sql in _TEMPLATES:
        match = re.fullmatch(rf"{pattern}[?.]?", normalized, flags=re.IGNORECASE | re.ASCII)
        if match:
            return sql, match.groups()
    return None
