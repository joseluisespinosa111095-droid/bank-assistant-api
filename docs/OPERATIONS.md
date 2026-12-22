# NURA operations guide

Application baseline `ebd1d58` · expected Alembic head `026`. See the [repository contract](../README.md) and [pilot acceptance checklist](HAPPY_PATHS.md). Verify the actual deployed commit and database revision separately.

## Release and rollback

1. Review the PR diff and the NURA tests workflow. Check that `python -m alembic heads` agrees with `EXPECTED_ALEMBIC_REVISION`. The private real estate pilot requires revisions 022–026, including when the module is disabled. Keep the last healthy commit and deploy ID.
2. For a schema change, confirm a restorable backup first, test on a disposable cluster, and review old and new application compatibility. Render runs `alembic upgrade head` on startup before Uvicorn. Verify the migration and runtime URLs target the intended database. Never log either URL.
3. Merging to main starts Render automatically. A post-push test failure alone does not stop that deploy. Watch the deploy until live, then run `python scripts/check_health.py` and compare the public health response's git_commit with the merged SHA. Smoke-test login, a scoped lead search, and the agenda with test records.
4. If an application-only release fails, use Render's last healthy deploy and reconcile main via a reviewed revert. An application rollback does not undo database changes. For schema incidents pause writes and agree on data recovery before switching databases.

## Recovery

CI tests logical recovery on synthetic data. It does not export customer information. In Render, open Nuradb → Recovery and record the actual earliest restorable time, latest export, owner and date of the latest successful restore drill. Those details are not returned by the service metadata API. See [Render recovery](https://render.com/docs/postgresql-backups).

For an incident, identify the last safe time in UTC, stop writes, and restore to a separate isolated instance. Confirm the expected revision, tenant counts, loan totals, last payment and booking timestamps, constraints and sequence positions. Measure recovery time and lost changes, obtain approval for cutover and reconcile writes. Retain the original instance through validation. Do not commit archives, connection URLs or data samples.

### Disposable PostgreSQL drill

The CI job uses PostgreSQL 18.7, a new nura_ci database and a loopback connection inside the service container. It migrates the empty database, submits two simultaneous loan requests with the same key and checks the immutable loan trigger. It then runs `bash scripts/restore_drill.sh` inside that container. The script requires PostgreSQL client tools, Bash, sha256sum, cmp, PGUSER and local authentication. It creates a new database and checks a custom-format archive, per-table content signatures, sequences, triggers and constraint validation. Use only in a disposable, quiescent test cluster. Discard the cluster after the job. Never point test variables at Render.

To reproduce outside CI, start a fresh loopback test cluster, create nura_ci and set NURA_TEST_POSTGRES_URL to the SQLAlchemy psycopg URL for that local database. Set PGPORT and PGUSER for the same cluster. Keep DATABASE_URL set to SQLite except for the migration command.

```bash
unset MIGRATION_DATABASE_URL
export DATABASE_URL=sqlite:///:memory:
DATABASE_URL="$NURA_TEST_POSTGRES_URL" python -m alembic upgrade head
python -m pytest -q tests/test_stage3_loans.py::test_06_postgres_triggers_and_concurrency
bash scripts/restore_drill.sh
```

## Network and regional placement

As of 2026-12-21 Pacific time, production is https://nura-crm-oregon.onrender.com on Render (nura-crm-oregon, Oregon). Nuradb remains in Oregon with external access disabled. Runtime and Alembic use the internal PostgreSQL URL. Startup runs `alembic upgrade head`, then `python -m scripts.check_private_db`, then Uvicorn. Keep NURA_EXPECTED_INTERNAL_HOST aligned with the internal hostname and ALLOWED_ORIGINS aligned with the HTTPS site.

The previous Ohio service NuraCRM is suspended. Its hostname does not redirect to the replacement. Users must sign in on the Oregon host. Prefer rolling back the application in Oregon. Resuming Ohio alone cannot restore access to the database. If regional failback is required, review the current egress ranges and permit only the required sources before testing connectivity. Remove temporary rules after recovery.

For same-region production, verify both runtime and migration connections over Render's internal network. Restrict external database access to required fixed egress ranges or disable it once no external clients remain. Verify health, the next deploy and backup access after each change. Keep the previous connection configuration in a secret store for rollback. See [Render connectivity](https://render.com/docs/postgresql-creating-connecting).

## Performance and alerts

On 2026-12-15 eight anonymous health checks from the development environment returned HTTP 200. Total time ranged from 3.26 to 4.54 seconds, median 3.82 seconds. Each measurement includes network and proxy costs. It cannot isolate database latency.

A local PostgreSQL 18.7 benchmark used 3,000 synthetic NEW leads, a name search matching 159, and a page of 12. After two warmups, the median of ten calls fell from 35.82 ms to 6.75 ms. SQL calls fell from three to two. Results matched, including counts across the tenant. Repeat with representative volume before projecting production latency.

The health workflow runs at minute 17 every six hours UTC or by manual dispatch. It checks the public HTTP response and database indicator, retries twice at ten-second intervals and fails the job after three failures. Check GitHub Actions notification preferences and the first scheduled run. The job uses Actions minutes, sends no custom messages and cannot detect every short outage. Render separately probes /api/health. On failure inspect service events, build and application logs, database status, disk and connection usage before taking action. Avoid publishing log payloads.

## Regional cutover checklist (Ohio to Oregon reference)

1. Record the live commit, start command, public hostname, trusted origins, secret references and existing external access rules in the private change record. Check recovery coverage and restore a backup in isolation. Confirm whether any other service, migration job or scheduled backup uses the external URL. Budget for overlapping services.
2. Test an Oregon web service in the same workspace against an isolated Oregon database with synthetic data. Pin the same revision as the comparison service. Start only Uvicorn, without automatic schema upgrades. Disable outbound integrations and preview deployments. Keep the Ohio service running. Check readiness, login, CSRF and cross-tenant denials.
3. Compare the same authenticated workload using the same seed, concurrency and warmup in both regions. Capture request counts, median, p95 and errors for auth/me, dashboard/summary, daily-queue, loans and customers. Do not infer network latency from local SQL counts. Reject a cutover with failed access checks or unexplained regressions.
4. For the approved production change, keep the live schema revision unchanged. In the Oregon service set DATABASE_URL and any MIGRATION_DATABASE_URL from the intended database's internal connection details. Independently copy the short internal hostname into NURA_EXPECTED_INTERNAL_HOST. Do not put credentials in a command or log. Run `python -m scripts.check_private_db` before routing any traffic. It checks both targets and reads the server address and Alembic revision. It does not change the schema or verify external firewall rules.
5. Confirm the public hostname plan first. A new service has a distinct Render URL. Verify links, trusted origins, cookies and sign-in on the intended host. Route traffic only after the production preflight passes. Check health, user sessions, module revocation and latency. Keep Ohio available for rollback and avoid duplicate jobs.
6. After the observation window, preserve any required fixed egress addresses and remove the all-IPv4 rule. If no external consumers remain, disable external access entirely. Recheck application, migrations and backup access. Verify a connection from outside the allowlist is rejected. For rollback, restore required Ohio connectivity first, validate its health, then restore routing. Keep the same database and avoid a schema downgrade.

[Render regions](https://render.com/docs/regions) and [Postgres access](https://render.com/docs/postgresql-creating-connecting).
