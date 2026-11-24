import polars as pl
# 1. Allowed chromosomes in human genome (1 to 22, X, Y, MT)

ALLOWED_CHROMOSOMES={str(x) for x in range (1,23)} | {"X","Y","MT"}

# 2. ClinVar simple clinical significance codes (-1, 0, 1)

ALLOWED_CLIN_SIG_SIMPLE= {-1,0,1}

def validate_coordinates(df: pl.DataFrame) -> pl.DataFrame:
    """  Finds rows where coordinates are biologically impossible."""

    invalid_rows=df.filter(

        (pl.col("Stop")<pl.col("Start")) | (pl.col("Start")<=0)
    )
    return invalid_rows


    
def validate_chromosomes(df: pl.DataFrame) -> pl.DataFrame:
    """Finds rows where the chromosome is not a valid human chromosome name.(conver into text chromosome before doing check)"""
    invalid_rows=df.filter(
        ~pl.col("Chromosome").cast(pl.String).is_in(ALLOWED_CHROMOSOMES)
    )

    return invalid_rows


def validate_clin_sig_simple(df: pl.DataFrame) -> pl.DataFrame:

    """ Finds rows where ClinSimple is not in {-1,0,1}."""
    invalid_rows=df.filter(
        ~pl.col("ClinSigSimple").is_in(ALLOWED_CLIN_SIG_SIMPLE)

    )
    return invalid_rows


def validate_dataset(df: pl.DataFrame)-> dict[str,int]:

    return{

        "ivalid_coordinates": len(validate_coordinates(df)),
        "ivalid_chromosomes": len(validate_chromosomes(df)),
        "ivalid_clin_sig_simple": len(validate_clin_sig_simple(df)),

    }