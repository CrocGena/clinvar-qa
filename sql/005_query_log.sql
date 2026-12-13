BEGIN;

CREATE TABLE IF NOT EXISTS public.query_log (
    query_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    logged_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    question TEXT NOT NULL,
    generated_sql TEXT,
    model_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok', 'rejected', 'error')),
    elapsed_ms BIGINT NOT NULL CHECK (elapsed_ms >= 0),
    result_row_count INTEGER CHECK (result_row_count >= 0),
    CHECK ((status = 'ok') = (result_row_count IS NOT NULL)),
    CHECK (status = 'error' OR generated_sql IS NOT NULL)
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'clinvar_query_logger') THEN
        CREATE ROLE clinvar_query_logger LOGIN NOINHERIT;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO clinvar_query_logger;
REVOKE ALL ON public.query_log FROM PUBLIC, clinvar_readonly, clinvar_query_logger;
GRANT INSERT (question, generated_sql, model_name, status, elapsed_ms, result_row_count)
ON public.query_log TO clinvar_query_logger;

COMMIT;
