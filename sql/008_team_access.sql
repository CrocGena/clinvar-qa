BEGIN;

CREATE TABLE IF NOT EXISTS public.app_users (
    user_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9_.-]{1,39}$'),
    role TEXT NOT NULL CHECK (role IN ('administrator', 'researcher')),
    token_digest TEXT NOT NULL UNIQUE CHECK (token_digest ~ '^[a-f0-9]{64}$'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at TIMESTAMPTZ
);

ALTER TABLE public.query_log
    ADD COLUMN IF NOT EXISTS app_user_id BIGINT REFERENCES public.app_users (user_id);
CREATE INDEX IF NOT EXISTS idx_query_log_user ON public.query_log (app_user_id, query_id DESC);
CREATE INDEX IF NOT EXISTS idx_query_log_retention ON public.query_log (logged_at);

CREATE OR REPLACE VIEW public.team_query_history AS
SELECT log.query_id, log.logged_at, log.app_user_id, users.username AS asked_by,
       log.model_name, log.status, log.elapsed_ms, log.result_row_count, log.etl_run_id,
       run.release_id, run.file_sha256
FROM public.query_log AS log
JOIN public.app_users AS users ON users.user_id = log.app_user_id
LEFT JOIN public.etl_runs AS run ON run.run_id = log.etl_run_id;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'clinvar_team') THEN
        CREATE ROLE clinvar_team LOGIN NOINHERIT;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO clinvar_team', current_database());
END $$;

REVOKE ALL ON public.app_users, public.team_query_history
FROM PUBLIC, clinvar_readonly, clinvar_query_logger;
REVOKE ALL ON public.query_log, public.variants, public.etl_runs FROM clinvar_team;
GRANT USAGE ON SCHEMA public TO clinvar_team;
GRANT SELECT (user_id, username, role, token_digest, revoked_at)
ON public.app_users TO clinvar_team;
GRANT SELECT ON public.team_query_history TO clinvar_team;
GRANT INSERT (app_user_id) ON public.query_log TO clinvar_query_logger;

COMMIT;
