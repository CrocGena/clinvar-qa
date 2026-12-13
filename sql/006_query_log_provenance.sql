BEGIN;

ALTER TABLE public.query_log
    ADD COLUMN IF NOT EXISTS etl_run_id INTEGER REFERENCES public.etl_runs (run_id);

GRANT INSERT (etl_run_id) ON public.query_log TO clinvar_query_logger;

-- Each import replaces the live variants together under one ETL run ID.
CREATE OR REPLACE VIEW public.qa_active_etl_run AS
SELECT etl_run_id
FROM public.variants
WHERE assembly = 'GRCh38'
LIMIT 1;

GRANT SELECT ON public.qa_active_etl_run TO clinvar_readonly;

COMMIT;
