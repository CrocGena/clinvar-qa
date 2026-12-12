"""Read and validate bounded batches from a ClinVar release TSV."""

from collections.abc import Iterator
from operator import itemgetter
from typing import TextIO

import polars as pl

from clinvar_qa.clean import COLUMN_MAPPING, clean_variants
from clinvar_qa.validate import filter_valid_variants

RAW_SCHEMA = dict.fromkeys(COLUMN_MAPPING, pl.String)
NUMERIC_COLUMNS = {
    "#AlleleID": pl.Int32,
    "VariationID": pl.Int32,
    "ClinSigSimple": pl.Int8,
    "Start": pl.Int64,
    "Stop": pl.Int64,
}
REQUIRED_VARIANT_COLUMNS = (
    "allele_id",
    "variation_id",
    "variant_type",
    "variant_name",
    "clinical_significance",
    "clin_sig_simple",
    "assembly",
    "chromosome",
    "start_pos",
    "stop_pos",
    "review_status",
)


def read_grch38_batches(source: TextIO, batch_size: int) -> Iterator[tuple[int, pl.DataFrame]]:
    """Yield the input row count and projected GRCh38 rows for each batch."""
    if batch_size < 1:
        raise ValueError("The batch size must be positive.")

    header = source.readline().rstrip("\r\n").split("\t")
    missing = COLUMN_MAPPING.keys() - set(header)
    if missing:
        raise ValueError(f"Missing ClinVar TSV columns: {', '.join(sorted(missing))}.")
    field_count = len(header)
    assembly_index = header.index("Assembly")
    select_columns = itemgetter(*(header.index(column) for column in COLUMN_MAPPING))

    source_rows = 0
    rows: list[tuple[str, ...]] = []
    for line_number, line in enumerate(source, start=2):
        fields = line.rstrip("\r\n").split("\t")
        if len(fields) != field_count:
            raise ValueError(f"Expected {field_count} TSV columns on line {line_number}.")
        source_rows += 1
        if fields[assembly_index] == "GRCh38":
            rows.append(select_columns(fields))
        if source_rows == batch_size:
            yield source_rows, pl.DataFrame(rows, schema=RAW_SCHEMA, orient="row")
            source_rows = 0
            rows = []

    if source_rows:
        yield source_rows, pl.DataFrame(rows, schema=RAW_SCHEMA, orient="row")


def clean_release_batch(raw: pl.DataFrame) -> pl.DataFrame:
    typed = raw.with_columns(
        pl.col(column).cast(dtype, strict=False) for column, dtype in NUMERIC_COLUMNS.items()
    )
    valid = filter_valid_variants(typed).filter(pl.col("#AlleleID") > 0, pl.col("VariationID") > 0)
    return clean_variants(valid).drop_nulls(REQUIRED_VARIANT_COLUMNS)
