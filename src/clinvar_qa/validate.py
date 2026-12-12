import polars as pl

# Allowed chromosomes in human genome (1 to 22, X, Y, MT)

ALLOWED_CHROMOSOMES={str(x) for x in range (1,23)} | {"X","Y","MT"}

# ClinVar simple clinical significance codes (-1, 0, 1)

ALLOWED_CLIN_SIG_SIMPLE= {-1,0,1}

INVALID_COORDINATES = (pl.col("Stop") < pl.col("Start")) | (pl.col("Start") <= 0)
INVALID_CHROMOSOME = ~pl.col("Chromosome").cast(pl.String).is_in(ALLOWED_CHROMOSOMES)
INVALID_SIGNIFICANCE = ~pl.col("ClinSigSimple").is_in(ALLOWED_CLIN_SIG_SIMPLE)


def validate_coordinates(df: pl.DataFrame) -> pl.DataFrame:
    """Find rows with coordinates outside the accepted range."""
    return df.filter(INVALID_COORDINATES)


def validate_chromosomes(df: pl.DataFrame) -> pl.DataFrame:
    """Find rows outside the set of supported chromosomes."""
    return df.filter(INVALID_CHROMOSOME)


def validate_clin_sig_simple(df: pl.DataFrame) -> pl.DataFrame:
    """Find rows with an unsupported ClinSigSimple code."""
    return df.filter(INVALID_SIGNIFICANCE)


def filter_valid_variants(df: pl.DataFrame) -> pl.DataFrame:
    """Keep rows with complete coordinates, chromosomes, and significance codes."""
    invalid = pl.any_horizontal(INVALID_COORDINATES, INVALID_CHROMOSOME, INVALID_SIGNIFICANCE)
    return df.filter(~invalid.fill_null(True))


def validate_dataset(df: pl.DataFrame)-> dict[str,int]:

    return{

        "ivalid_coordinates": len(validate_coordinates(df)),
        "ivalid_chromosomes": len(validate_chromosomes(df)),
        "ivalid_clin_sig_simple": len(validate_clin_sig_simple(df)),

    }
