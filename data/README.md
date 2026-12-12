# ClinVar Data Source & Provenance

- **Source URL:** https://ftp.ncbi.nlm.nih.gov/pub/clinvar/tab_delimited/variant_summary.txt.gz
- **Update Cadence:** Updated weekly by NCBI; archived monthly on the first Thursday of each month.
- **License / Terms of Use:** Public domain data provided by NCBI/NIH (no patient-level clinical records).
- **Local Download Snapshot:**
  - **SHA-256 Checksum:** dcaceeef53664d137d1166da43685d46e1c5684269fc3217016c1c07607b33ac
  - **Download Timestamp (UTC):** 2026-11-21T11:47:14Z

## Full-release trial

The December 12, 2026 trial loaded `snapshot-2026-11-21` into a disposable
PostgreSQL 16.16 database using Polars 1.19.0. The archive matched the
SHA-256 above.

| Import count | Rows |
| --- | ---: |
| Source rows | 9,355,006 |
| GRCh38 rows | 4,643,848 |
| GRCh38 rows rejected by validation | 244,642 |
| Additional valid placements for an existing Variation ID | 893 |
| Published GRCh38 variants | 4,398,313 |

The read-only view returned all 4,398,313 published rows. The query runner
returned 333 variants for `gene_symbol = 'HFE'` on this snapshot.
