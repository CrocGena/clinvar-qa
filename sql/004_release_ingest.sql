ALTER TABLE public.etl_runs
    ADD COLUMN IF NOT EXISTS release_id TEXT,
    ADD COLUMN IF NOT EXISTS source_row_count BIGINT,
    ADD COLUMN IF NOT EXISTS grch38_row_count BIGINT,
    ADD COLUMN IF NOT EXISTS rejected_row_count BIGINT,
    ADD COLUMN IF NOT EXISTS duplicate_row_count BIGINT,
    ALTER COLUMN downloaded_at DROP NOT NULL;
