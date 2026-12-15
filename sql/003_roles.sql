DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname= 'clinvar_readonly') THEN
        CREATE ROLE clinvar_readonly LOGIN PASSWORD 'readonly_changeme' NOINHERIT;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO clinvar_readonly', current_database());
END $$;

GRANT USAGE ON SCHEMA public TO clinvar_readonly;

GRANT SELECT ON variants_grch38, gene_summary,
significance_summary, chromosome_summary TO clinvar_readonly;

REVOKE ALL ON variants, etl_runs FROM clinvar_readonly;
