# ClinVar Data Dictionary

Source table: `variant_summary.txt.gz` (NCBI ClinVar tab-delimited release).  
Only the 15 core columns below are retained in PostgreSQL; all records are filtered to assembly `GRCh38` to prevent duplicate variant counts across genome builds.

| Raw Column | PostgreSQL Column | SQL Type | Nullable | Description & Validation Rules |
| :--- | :--- | :--- | :--- | :--- |
| `#AlleleID` | `allele_id` | `INTEGER` | No | Unique NCBI allele identifier (`> 0`). Leading `#` stripped on ingest. |
| `VariationID` | `variation_id` | `INTEGER` | No | Primary key (`> 0`). Unique per variant once filtered to `GRCh38`. |
| `Type` | `variant_type` | `TEXT` | No | Variant category (e.g., `single nucleotide variant`, `Deletion`, `Duplication`). |
| `Name` | `variant_name` | `TEXT` | No | Standard HGVS variant expression. |
| `GeneSymbol` | `gene_symbol` | `TEXT` | Yes | Official HGNC gene symbol. Raw `-` values normalized to `NULL`. |
| `HGNC_ID` | `hgnc_id` | `TEXT` | Yes | HGNC identifier (e.g., `HGNC:1100`). Raw `-` normalized to `NULL`. |
| `ClinicalSignificance` | `clinical_significance` | `TEXT` | No | Germline clinical classification (e.g., `Pathogenic`, `Benign`, `Uncertain significance`). Raw `-` mapped to `Not provided`. |
| `ClinSigSimple` | `clin_sig_simple` | `SMALLINT` | No | Simplified integer code: `-1` (no interpretation), `0` (not pathogenic/likely pathogenic), `1` (pathogenic/likely pathogenic). |
| `LastEvaluated` | `last_evaluated` | `DATE` | Yes | Most recent evaluation date (`Mon DD, YYYY` parsed to ISO date). Raw `-` normalized to `NULL`. |
| `PhenotypeIDS` | `phenotype_ids` | `TEXT` | Yes | Pipe/semicolon-delimited condition database IDs (MedGen, OMIM, Orphanet). Raw `-` normalized to `NULL`. |
| `PhenotypeList` | `phenotype_list` | `TEXT` | Yes | Pipe/semicolon-delimited human-readable condition names. Raw `-` normalized to `NULL`. |
| `Assembly` | `assembly` | `TEXT` | No | Reference genome build. Filtered strictly to `GRCh38`. |
| `Chromosome` | `chromosome` | `TEXT` | No | Chromosome identifier (`1`–`22`, `X`, `Y`, `MT`). Unplaced/invalid values dropped. |
| `Start` | `start_pos` | `BIGINT` | No | 1-based start coordinate on `GRCh38` (`> 0`). |
| `Stop` | `stop_pos` | `BIGINT` | No | 1-based stop coordinate on `GRCh38` (`>= start_pos`). |
| `ReviewStatus` | `review_status` | `TEXT` | No | ClinVar star-rating review status string (e.g., `criteria provided, single submitter`). |