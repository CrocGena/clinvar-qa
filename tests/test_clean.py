import polars as pl

from clinvar_qa.clean import clean_variants

FIXTURE_PATH = "tests/fixtures/sample_variants.tsv"


def test_clean_filters_to_grch38():
    """Verify that only GRCh38 variants remain (exactly 25 out of 50)."""
    df = pl.read_csv(FIXTURE_PATH, separator="\t")
    cleaned = clean_variants(df)
    
    # All rows must be GRCh38
    assert (cleaned["assembly"] == "GRCh38").all()
    # 50 rows in sample had 25 GRCh37 and 25 GRCh38:
    assert len(cleaned) == 25


def test_clean_parses_date_type():
    """Verify that last_evaluated is a real Date column, not a String."""
    df = pl.read_csv(FIXTURE_PATH, separator="\t")
    cleaned = clean_variants(df)
    
    assert cleaned["last_evaluated"].dtype == pl.Date


def test_clean_replaces_dashes():
    """Verify that '-' sentinel values are converted to NULL."""
    df = pl.read_csv(FIXTURE_PATH, separator="\t")
    cleaned = clean_variants(df)
    
    # Check that gene_symbol doesn't contain '-'
    dashes = cleaned.filter(pl.col("gene_symbol") == "-")
    assert len(dashes) == 0