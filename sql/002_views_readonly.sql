
CREATE OR REPLACE VIEW variants_grch38 AS
SELECT variation_id, 
 allele_id, 
 variant_type, 
 variant_name, 
 gene_symbol, 
 hgnc_id, 
 clinical_significance, 
 clin_sig_simple, 
 last_evaluated,
 phenotype_list, 
 chromosome, 
 start_pos, 
 stop_pos, 
 review_status 
 FROM variants
 WHERE assembly = 'GRCh38';
 

CREATE OR REPLACE VIEW gene_summary AS
SELECT gene_symbol,
COUNT(*) AS total_variants,
COUNT(*) FILTER (WHERE clin_sig_simple = 1) AS pathogenic_count,
COUNT(*) FILTER (WHERE clin_sig_simple = 0) AS benign_or_other_count,
COUNT(*) FILTER (WHERE clin_sig_simple = -1) AS uncertain_count
FROM variants
WHERE assembly = 'GRCh38' AND gene_symbol IS NOT NULL
GROUP BY gene_symbol;

CREATE OR REPLACE VIEW significance_summary AS
SELECT clinical_significance, COUNT(*) AS variant_count
FROM variants WHERE assembly = 'GRCh38'
GROUP BY clinical_significance;

CREATE OR REPLACE VIEW chromosome_summary AS
SELECT chromosome, 
COUNT(*) AS variant_count, 
COUNT(DISTINCT gene_symbol) AS gene_count
FROM variants
WHERE assembly = 'GRCh38'
GROUP BY chromosome;



