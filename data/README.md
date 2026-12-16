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

## Full updater rehearsal

On December 17, 2026, the update job published the retained
`snapshot-2026-11-21` archive in a disposable PostgreSQL 16.16 database.
The stage-only check matched the counts above and showed the 25-row sample
as active. The manifest required at least 4,398,313 retained rows and
allowed up to 244,642 validation rejections for the recorded SHA-256.

The archive and the WSL virtual disk for publication were stored on
Windows drive `D:`. The read-only view confirmed 4,398,313 active rows
after publication, including 333 HFE variants.

The browser showed the release ID, checksum, and executed SQL for both
roles. The researcher saw their own query history, and the administrator
saw both users' entries. Gemma 3 4B generated a query that returned 333
HFE variants. The revoked researcher token received HTTP 401 on the
questions and history endpoints.
