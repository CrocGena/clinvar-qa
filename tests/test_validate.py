import polars as pl 

from clinvar_qa.validate import (
    validate_coordinates,
    validate_chromosomes,
    validate_clin_sig_simple,
    validate_dataset,
)

FIXTURE_PATH="tests/fixtures/sample_variants.tsv"


def test_sample_fixture_has_valid_coordinates():
    """Test that our 50-row sample fixture has zero coordinate errors."""
    df=pl.read_csv(FIXTURE_PATH,separator="\t")
    invalid_coordinates=validate_coordinates(df)
    assert len(invalid_coordinates) == 0
    

def test_sample_fixture_has_valid_chromosomes():

    """Test that our 50-row sample fixture has zero invalid chromosomes."""
    df=pl.read_csv(FIXTURE_PATH,separator="\t")
    invalid_chromosomes=validate_chromosomes(df)
    assert len(invalid_chromosomes) == 0


def test_sample_fixture_has_valid_clin_sig_simple():
    df=pl.read_csv(FIXTURE_PATH,separator="\t")
    invalid_clin_sig_simple=validate_clin_sig_simple(df)
    assert len(invalid_clin_sig_simple) == 0


def test_catches_impossible_coordinates():
    """Test that validate_coordinates detects when Stop < Start."""
    fake_bad_data= pl.DataFrame({
        "Start": [5000, 100],
        "Stop": [1000,200],     # First row is invalid (Stop 1000 < Start 5000)
        })
    bad_rows=validate_coordinates(fake_bad_data)
    assert len(bad_rows)==1
