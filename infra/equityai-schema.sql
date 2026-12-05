
CREATE TABLE IF NOT EXISTS equityai.audit (
	id VARCHAR(64) NOT NULL, 
	user_id VARCHAR(64) NOT NULL, 
	action VARCHAR(80) NOT NULL, 
	payload TEXT NOT NULL, 
	created_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_audit_user_id ON equityai.audit (user_id);
ALTER TABLE equityai.audit ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.audit;
CREATE POLICY app_access ON equityai.audit TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT ON equityai.audit TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.auth_actions (
	token_hash VARCHAR(64) NOT NULL, 
	user_id VARCHAR(64) NOT NULL, 
	kind VARCHAR(24) NOT NULL, 
	expires_at VARCHAR(40) NOT NULL, 
	consumed_at VARCHAR(40), 
	PRIMARY KEY (token_hash)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_auth_actions_user_id ON equityai.auth_actions (user_id);
ALTER TABLE equityai.auth_actions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.auth_actions;
CREATE POLICY app_access ON equityai.auth_actions TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.auth_actions TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.auth_states (
	user_id VARCHAR(64) NOT NULL, 
	email_verified INTEGER NOT NULL, 
	mfa_secret TEXT NOT NULL, 
	mfa_enabled INTEGER NOT NULL, 
	last_totp_step INTEGER NOT NULL, 
	recovery_hashes TEXT NOT NULL, 
	PRIMARY KEY (user_id)
)

;
ALTER TABLE equityai.auth_states ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.auth_states;
CREATE POLICY app_access ON equityai.auth_states TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.auth_states TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.jobs (
	id VARCHAR(64) NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	payload TEXT NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	attempts INTEGER NOT NULL, 
	error TEXT NOT NULL, 
	created_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_jobs_status ON equityai.jobs (status);
ALTER TABLE equityai.jobs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.jobs;
CREATE POLICY app_access ON equityai.jobs TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.jobs TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.market_pointers (
	symbol VARCHAR(32) NOT NULL, 
	snapshot_id VARCHAR(64) NOT NULL, 
	PRIMARY KEY (symbol)
)

;
ALTER TABLE equityai.market_pointers ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.market_pointers;
CREATE POLICY app_access ON equityai.market_pointers TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.market_pointers TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.market_snapshots (
	id VARCHAR(64) NOT NULL, 
	symbol VARCHAR(32) NOT NULL, 
	source_id VARCHAR(32) NOT NULL, 
	payload TEXT NOT NULL, 
	retrieved_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_market_snapshots_symbol ON equityai.market_snapshots (symbol);
CREATE INDEX IF NOT EXISTS ix_equityai_market_snapshots_source_id ON equityai.market_snapshots (source_id);
ALTER TABLE equityai.market_snapshots ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.market_snapshots;
CREATE POLICY app_access ON equityai.market_snapshots TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT ON equityai.market_snapshots TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.observations (
	id VARCHAR(64) NOT NULL, 
	instrument_id VARCHAR(32) NOT NULL, 
	field VARCHAR(64) NOT NULL, 
	payload TEXT NOT NULL, 
	published_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_observations_instrument_id ON equityai.observations (instrument_id);
CREATE INDEX IF NOT EXISTS ix_equityai_observations_published_at ON equityai.observations (published_at);
ALTER TABLE equityai.observations ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.observations;
CREATE POLICY app_access ON equityai.observations TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT ON equityai.observations TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.provider_credentials (
	id VARCHAR(32) NOT NULL, 
	encrypted_secret TEXT NOT NULL, 
	metadata_json TEXT NOT NULL, 
	updated_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
ALTER TABLE equityai.provider_credentials ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.provider_credentials;
CREATE POLICY app_access ON equityai.provider_credentials TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.provider_credentials TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.resources (
	id VARCHAR(128) NOT NULL, 
	user_id VARCHAR(64) NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	payload TEXT NOT NULL, 
	created_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_resources_kind ON equityai.resources (kind);
CREATE INDEX IF NOT EXISTS ix_equityai_resources_user_id ON equityai.resources (user_id);
ALTER TABLE equityai.resources ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.resources;
CREATE POLICY app_access ON equityai.resources TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.resources TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.schema_revisions (
	version VARCHAR(50) NOT NULL, 
	applied_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (version)
)

;
ALTER TABLE equityai.schema_revisions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.schema_revisions;
CREATE POLICY app_access ON equityai.schema_revisions TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT ON equityai.schema_revisions TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.sessions (
	token_hash VARCHAR(64) NOT NULL, 
	user_id VARCHAR(64) NOT NULL, 
	expires_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (token_hash)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_sessions_user_id ON equityai.sessions (user_id);
ALTER TABLE equityai.sessions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.sessions;
CREATE POLICY app_access ON equityai.sessions TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.sessions TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.usage (
	id VARCHAR(128) NOT NULL, 
	user_id VARCHAR(64) NOT NULL, 
	day VARCHAR(10) NOT NULL, 
	feature VARCHAR(30) NOT NULL, 
	count INTEGER NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE INDEX IF NOT EXISTS ix_equityai_usage_user_id ON equityai.usage (user_id);
CREATE INDEX IF NOT EXISTS ix_equityai_usage_day ON equityai.usage (day);
ALTER TABLE equityai.usage ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.usage;
CREATE POLICY app_access ON equityai.usage TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.usage TO equityai_app;

CREATE TABLE IF NOT EXISTS equityai.users (
	id VARCHAR(64) NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	password_hash TEXT NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	plan VARCHAR(20) NOT NULL, 
	demo INTEGER NOT NULL, 
	created_at VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id)
)

;
CREATE UNIQUE INDEX IF NOT EXISTS ix_equityai_users_email ON equityai.users (email);
ALTER TABLE equityai.users ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app_access ON equityai.users;
CREATE POLICY app_access ON equityai.users TO equityai_app USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE, DELETE ON equityai.users TO equityai_app;
CREATE OR REPLACE FUNCTION equityai.reject_mutation() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN RAISE EXCEPTION 'Immutable source and audit records may only be appended'; END $$;
REVOKE ALL ON FUNCTION equityai.reject_mutation() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION equityai.reject_mutation() TO equityai_app;
DROP TRIGGER IF EXISTS immutable_record ON equityai.audit; CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON equityai.audit FOR EACH ROW EXECUTE FUNCTION equityai.reject_mutation();
DROP TRIGGER IF EXISTS immutable_record ON equityai.observations; CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON equityai.observations FOR EACH ROW EXECUTE FUNCTION equityai.reject_mutation();
DROP TRIGGER IF EXISTS immutable_record ON equityai.market_snapshots; CREATE TRIGGER immutable_record BEFORE UPDATE OR DELETE ON equityai.market_snapshots FOR EACH ROW EXECUTE FUNCTION equityai.reject_mutation();
INSERT INTO equityai.schema_revisions (version,applied_at) VALUES ('equityai_002',now()::text) ON CONFLICT DO NOTHING;
CREATE INDEX IF NOT EXISTS ix_observation_reference_review ON equityai.observations (field, published_at DESC, id DESC) WHERE field IN ('metric_reference_review', 'metric_review_withdrawal');
