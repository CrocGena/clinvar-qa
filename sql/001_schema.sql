CREATE TABLE IF NOT EXISTS etl_runs (
    run_id          SERIAL PRIMARY KEY,
    source_url      TEXT NOT NULL,
    file_sha256     TEXT NOT NULL,
    downloaded_at   TIMESTAMPTZ NOT NULL,
    loaded_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    row_count       INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS variants(

    variation_id   INTEGER PRIMARY KEY,
    allele_id    INTEGER NOT NULL,
    variant_type TEXT NOT NULL,
    variant_name TEXT NOT NULL,
    gene_symbol  TEXT, 
    hgnc_id TEXT ,
    clinical_significance TEXT NOT NULL,
    clin_sig_simple SMALLINT NOT NULL,
    last_evaluated DATE, 
    phenotype_ids TEXT, 
    phenotype_list TEXT, 
    assembly TEXT NOT NULL,
    chromosome TEXT NOT NULL,
    start_pos BIGINT NOT NULL,
    stop_pos BIGINT NOT NULL,
    review_status TEXT NOT NULL,
    etl_run_id INTEGER REFERENCES etl_runs(run_id),

    CONSTRAINT chk_coordinates CHECK (stop_pos >= start_pos)


);


CREATE INDEX IF NOT EXISTS idx_variant_chr_pos ON variants(chromosome, start_pos, stop_pos);
CREATE INDEX IF NOT EXISTS idx_variant_clinsig_gene ON variants(gene_symbol,clin_sig_simple );
CREATE INDEX IF NOT EXISTS idx_variant_type ON variants(variant_type);
CREATE INDEX IF NOT EXISTS idx_variant_clin_sig ON variants(clinical_significance);
