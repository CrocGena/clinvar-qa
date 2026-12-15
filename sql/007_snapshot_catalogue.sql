BEGIN;

CREATE OR REPLACE VIEW public.qa_snapshots AS
SELECT run.run_id, run.release_id, run.file_sha256, run.loaded_at, run.row_count,
       (active.etl_run_id IS NOT NULL) AS active
FROM public.etl_runs AS run
LEFT JOIN public.qa_active_etl_run AS active ON active.etl_run_id = run.run_id;

GRANT SELECT ON public.qa_snapshots TO clinvar_readonly;

COMMIT;
