CREATE OR REPLACE FUNCTION casefile_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'table % is append-only', TG_TABLE_NAME; END $$;
DROP TRIGGER IF EXISTS audit_ro ON audit_log;
CREATE TRIGGER audit_ro BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION casefile_append_only();
DROP TRIGGER IF EXISTS hitl_ro ON hitl_decisions;
CREATE TRIGGER hitl_ro BEFORE UPDATE OR DELETE ON hitl_decisions FOR EACH ROW EXECUTE FUNCTION casefile_append_only();
DROP TRIGGER IF EXISTS snap_ro ON snapshots;
CREATE TRIGGER snap_ro BEFORE UPDATE OR DELETE ON snapshots FOR EACH ROW EXECUTE FUNCTION casefile_append_only();
