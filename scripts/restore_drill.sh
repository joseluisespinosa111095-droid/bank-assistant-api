#!/usr/bin/env bash
# Run only inside an isolated test cluster with synthetic data, after pytest.
set -euo pipefail
umask 077
export PGHOST=127.0.0.1
unset PGHOSTADDR PGSERVICE PGDATABASE
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
snapshot() {
    psql -XqAt -v ON_ERROR_STOP=1 -d "$1" <<'SQL'
SELECT version_num FROM alembic_version;
SELECT format('SELECT %L, count(*), md5(coalesce(string_agg(h, '''' ORDER BY h), '''')) FROM (SELECT md5(row_to_json(t)::text) h FROM public.%I t) x', tablename, tablename)
FROM pg_tables WHERE schemaname='public' ORDER BY tablename
\gexec
SELECT sequencename, last_value FROM pg_sequences WHERE schemaname='public' ORDER BY 1;
SELECT event_object_table, trigger_name, event_manipulation FROM information_schema.triggers
WHERE trigger_schema='public' ORDER BY 1,2,3;
SELECT conrelid::regclass, conname, convalidated FROM pg_constraint
WHERE connamespace='public'::regnamespace ORDER BY conrelid::regclass::text,conname;
SQL
}
test "$(psql -XAt -d nura_ci -c "SELECT count(*) FROM loans WHERE idempotency_key='test-pg-immutability-1'")" = 1
snapshot nura_ci > before
pg_dump --no-owner --no-acl -Fc -d nura_ci -f sample.dump
sha256sum sample.dump > digest
sha256sum --check digest
target="nura_restore_${RANDOM}_$$"
createdb --template=template0 "$target"
pg_restore --single-transaction --exit-on-error --no-owner --no-acl -d "$target" sample.dump
snapshot "$target" > after
cmp before after
echo "Verified restore on $target at revision $(head -1 after)"
