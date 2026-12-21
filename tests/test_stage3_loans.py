"""Automated Stage 3 Loans engine, idempotency, financial semantics, and RBAC tests.

Adapted to Alembic 013 multitenant architecture with isolated per-test SQLite DBs
(or optional NURA_TEST_POSTGRES_URL) and clean dependency_overrides teardown.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import timedelta
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import DBAPIError

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ["ENVIRONMENT"] = "development"
os.environ["RENDER"] = "false"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ["RATE_LIMIT_HMAC_SECRET"] = "test-secret-key-at-least-32-chars-long-abc123"

import main
from models import CustomerModel, TenantModel, UserModel
from services.financial_engine import LoanFinancialEngine

PG_TEST_URL = os.getenv("NURA_TEST_POSTGRES_URL", "").strip()
is_postgres = "postgresql" in PG_TEST_URL
if is_postgres and ("primerbase" in PG_TEST_URL or "render.com" in PG_TEST_URL):
    raise RuntimeError("CRITICAL: Test database URL points to production!")


def _clean_env(extra: dict | None = None) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DATABASE_URL", "MIGRATION_DATABASE_URL", "RENDER", "ENVIRONMENT")
    }
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["RENDER"] = "false"
    env["ENVIRONMENT"] = "development"
    env["RATE_LIMIT_HMAC_SECRET"] = "test-secret-key-at-least-32-chars-long-abc123"
    if extra:
        env.update(extra)
    return env


def _make_sqlite_engine(db_path: Path):
    eng = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(eng, "connect")
    def _configure_sqlite(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=10000")
        cur.close()

    return eng


@pytest.fixture(scope="session")
def migrated_stage3_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("stage3_template")
    tmpl_db = tmpl_dir / "template_013.db"
    env = _clean_env(
        {
            "MIGRATION_DATABASE_URL": f"sqlite:///{tmpl_db.as_posix()}",
            "DATABASE_URL": f"sqlite:///{tmpl_db.as_posix()}",
        }
    )
    res = subprocess.run(
        [sys.executable, "-B", "-m", "alembic", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Alembic upgrade failed:\n{res.stdout}\n{res.stderr}"
    return tmpl_db


@pytest.fixture()
def stage3_env(migrated_stage3_template_db: Path, tmp_path: Path):
    if is_postgres:
        eng = create_engine(PG_TEST_URL)
    else:
        db_file = tmp_path / "stage3_case.db"
        shutil.copy2(migrated_stage3_template_db, db_file)
        eng = _make_sqlite_engine(db_file)

    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[main.get_db] = _override_get_db
    try:
        yield {"engine": eng, "SessionLocal": SessionLocal}
    finally:
        main.app.dependency_overrides.clear()
        eng.dispose()


def _create_user_and_login(SessionLocal, *, role: str = "OWNER_ADMIN", email: str = "test.admin@nura.crm"):
    pw = "Password123!"
    db = SessionLocal()
    try:
        default_t = db.query(TenantModel).filter(TenantModel.slug == "default-org").first()
        user = UserModel(
            tenant_id=default_t.id,
            email=email,
            full_name="Test User",
            password_hash=main.pwd_context.hash(pw),
            role=role,
            is_superadmin=False,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        tenant_id = default_t.id
        user_id = user.id
    finally:
        db.close()

    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/auth/login", json={"email": email, "password": pw})
    assert response.status_code == 200, f"Login failed for {email}: {response.status_code} {response.text}"
    csrf_cookie = client.cookies.get("csrf_token")
    assert csrf_cookie
    return client, {"Origin": "http://localhost", "X-CSRF-Token": csrf_cookie}, tenant_id, user_id


def _seed_customer(SessionLocal, tenant_id: int, user_id: int, number: str, name: str, phone: str) -> int:
    db = SessionLocal()
    try:
        cust = CustomerModel(
            tenant_id=tenant_id,
            customer_number=number,
            full_legal_name=name,
            phone_primary=phone,
            phone_primary_normalized=phone,
            owner_user_id=user_id,
            created_by_user_id=user_id,
        )
        db.add(cust)
        db.commit()
        db.refresh(cust)
        return cust.id
    finally:
        db.close()


# --- TEST 1: FINANCIAL ENGINE REFERENCE CASE ---
def test_01_engine_reference_case_50k_16w_4m():
    res = LoanFinancialEngine.calculate_flat_schedule(
        principal_pesos=50000.0,
        monthly_rate_percent=10.0,
        assumed_interest_months=4,
        term_weeks=16,
        first_payment_date_iso="2026-11-02",
    )

    assert res["principal_cents"] == 5000000
    assert res["monthly_interest_rate_bps"] == 1000
    assert res["monthly_interest_amount_cents"] == 500000
    assert res["months_count"] == 4
    assert res["installments_count"] == 16
    assert res["total_interest_cents"] == 2000000
    assert res["total_repayment_cents"] == 7000000
    assert res["regular_installment_cents"] == 437500
    assert res["final_installment_cents"] == 437500
    assert len(res["schedule"]) == 16
    assert res["schedule"][-1]["ending_principal_cents"] == 0


# --- TEST 2: ROUNDING & SCHEDULE SUM INVARIANTS ---
def test_02_engine_rounding_and_schedule_sum_invariants():
    res = LoanFinancialEngine.calculate_flat_schedule(
        principal_pesos=10000.0,
        monthly_rate_percent=7.75,
        assumed_interest_months=3,
        term_weeks=17,
        first_payment_date_iso="2026-11-02",
    )

    sum_principal = sum(inst["principal_due_cents"] for inst in res["schedule"])
    sum_interest = sum(inst["interest_due_cents"] for inst in res["schedule"])
    sum_scheduled = sum(inst["scheduled_payment_cents"] for inst in res["schedule"])

    assert sum_principal == res["principal_cents"]
    assert sum_interest == res["total_interest_cents"]
    assert sum_scheduled == res["total_repayment_cents"]
    assert res["schedule"][-1]["ending_principal_cents"] == 0


# --- TEST 3: IDEMPOTENCY REPLAY & CONFLICT ---
def test_03_idempotency_replay_and_conflict(stage3_env):
    SessionLocal = stage3_env["SessionLocal"]
    client, headers, tenant_id, user_id = _create_user_and_login(SessionLocal, role="CREDIT_ADVISOR")
    _, _, _, today_local = main.get_local_day_bounds_utc()
    start_iso = today_local.isoformat()
    first_pay_iso = (today_local + timedelta(days=7)).isoformat()

    try:
        cust_id = _seed_customer(SessionLocal, tenant_id, user_id, "CUST-00001", "Test Borrower", "5512345678")
        payload = {
            "idempotency_key": "test-idem-key-12345",
            "customer_id": cust_id,
            "product_name": "Personal Loan",
            "principal_pesos": 50000.0,
            "monthly_interest_rate_percent": 10.0,
            "assumed_interest_months": 4,
            "term_installments_count": 16,
            "start_date": start_iso,
            "first_payment_date": first_pay_iso,
        }

        res1 = client.post("/api/loans", json=payload, headers=headers)
        assert res1.status_code == 200, res1.text
        data1 = res1.json()
        assert data1["idempotent_replay"] is False
        loan_num = data1["loan"]["loan_number"]

        res2 = client.post("/api/loans", json=payload, headers=headers)
        assert res2.status_code == 200, res2.text
        data2 = res2.json()
        assert data2["idempotent_replay"] is True
        assert data2["loan"]["loan_number"] == loan_num

        payload_diff = dict(payload)
        payload_diff["principal_pesos"] = 60000.0
        res3 = client.post("/api/loans", json=payload_diff, headers=headers)
        assert res3.status_code == 409
    finally:
        client.close()


# --- TEST 4: FINANCIAL SEMANTICS & ACCRUAL SEPARATION ---
def test_04_financial_semantics_and_accrual_separation(stage3_env):
    SessionLocal = stage3_env["SessionLocal"]
    client, headers, tenant_id, user_id = _create_user_and_login(SessionLocal, role="OWNER_ADMIN")
    _, _, _, today_local = main.get_local_day_bounds_utc()
    start_iso = today_local.isoformat()
    first_pay_iso = (today_local + timedelta(days=7)).isoformat()

    try:
        cust_id = _seed_customer(SessionLocal, tenant_id, user_id, "CUST-00002", "Borrower Two", "5587654321")
        payload = {
            "idempotency_key": "test-idem-semantics-999",
            "customer_id": cust_id,
            "product_name": "Personal Loan",
            "principal_pesos": 50000.0,
            "monthly_interest_rate_percent": 10.0,
            "assumed_interest_months": 4,
            "term_installments_count": 16,
            "start_date": start_iso,
            "first_payment_date": first_pay_iso,
        }

        res = client.post("/api/loans", json=payload, headers=headers)
        assert res.status_code == 200, res.text
        loan_id = res.json()["loan"]["id"]

        loan_detail = client.get(f"/api/loans/{loan_id}").json()
        assert loan_detail["unpaid_principal_cents"] == 0
        assert loan_detail["remaining_contract_total_cents"] == 0

        res_app = client.post(f"/api/loans/{loan_id}/approve", json={"approval_notes": "OK"}, headers=headers)
        assert res_app.status_code == 200

        res_act = client.post(
            f"/api/loans/{loan_id}/activate",
            json={
                "confirm_disbursement": True,
                "disbursement_method": "SPEI_TRANSFER",
                "disbursement_reference": "SPEI-REF-001",
            },
            headers=headers,
        )
        assert res_act.status_code == 200

        active_loan = res_act.json()
        assert active_loan["status"] == "ACTIVE"
        assert active_loan["unpaid_principal_cents"] == 5000000
        assert active_loan["remaining_contractual_interest_cents"] == 2000000
        assert active_loan["remaining_contract_total_cents"] == 7000000
        assert active_loan["current_payable_amount_cents"] == 0
    finally:
        client.close()


# --- TEST 5: RBAC & LIFECYCLE TRANSITIONS ---
def test_05_rbac_and_lifecycle_transitions(stage3_env):
    SessionLocal = stage3_env["SessionLocal"]
    sales_client, sales_headers, tenant_id, sales_id = _create_user_and_login(
        SessionLocal, role="SALES_AGENT", email="sales@nura.crm"
    )
    admin_client, admin_headers, _, _ = _create_user_and_login(
        SessionLocal, role="OWNER_ADMIN", email="admin@nura.crm"
    )
    _, _, _, today_local = main.get_local_day_bounds_utc()
    start_iso = today_local.isoformat()
    first_pay_iso = (today_local + timedelta(days=7)).isoformat()

    try:
        cust_id = _seed_customer(SessionLocal, tenant_id, sales_id, "CUST-00003", "Borrower Three", "5511223344")
        payload = {
            "idempotency_key": "test-idem-rbac-777",
            "customer_id": cust_id,
            "product_name": "Business Loan",
            "principal_pesos": 100000.0,
            "monthly_interest_rate_percent": 8.0,
            "assumed_interest_months": 3,
            "term_installments_count": 12,
            "start_date": start_iso,
            "first_payment_date": first_pay_iso,
        }

        res = sales_client.post("/api/loans", json=payload, headers=sales_headers)
        assert res.status_code == 200, res.text
        loan_id = res.json()["loan"]["id"]

        res_app_fail = sales_client.post(f"/api/loans/{loan_id}/approve", json={}, headers=sales_headers)
        assert res_app_fail.status_code == 403

        res_app_ok = admin_client.post(f"/api/loans/{loan_id}/approve", json={}, headers=admin_headers)
        assert res_app_ok.status_code == 200
        assert res_app_ok.json()["status"] == "APPROVED"

        res_act = admin_client.post(
            f"/api/loans/{loan_id}/activate",
            json={
                "confirm_disbursement": True,
                "disbursement_method": "BANK_DEPOSIT",
                "disbursement_reference": "DEP-999",
            },
            headers=admin_headers,
        )
        assert res_act.status_code == 200
        assert res_act.json()["status"] == "ACTIVE"

        res_dup = admin_client.post(
            f"/api/loans/{loan_id}/activate",
            json={
                "confirm_disbursement": True,
                "disbursement_method": "BANK_DEPOSIT",
                "disbursement_reference": "DEP-999",
            },
            headers=admin_headers,
        )
        assert res_dup.status_code == 409
    finally:
        sales_client.close()
        admin_client.close()


# --- TEST 6: POSTGRESQL SPECIFIC TESTS (TRIGGERS & CONCURRENCY) ---
@pytest.mark.skipif(not is_postgres, reason="Requires PostgreSQL database for triggers and advisory locks.")
def test_06_postgres_triggers_and_concurrency(stage3_env):
    SessionLocal = stage3_env["SessionLocal"]
    client, headers, tenant_id, user_id = _create_user_and_login(
        SessionLocal, role="OWNER_ADMIN", email="pg.admin@nura.crm"
    )
    _, _, _, today_local = main.get_local_day_bounds_utc()
    start_iso = today_local.isoformat()
    first_pay_iso = (today_local + timedelta(days=7)).isoformat()

    try:
        cust_id = _seed_customer(SessionLocal, tenant_id, user_id, "CUST-PG-01", "PG Borrower", "5599887766")
        payload = {
            "idempotency_key": "test-pg-immutability-1",
            "customer_id": cust_id,
            "product_name": "Personal Loan",
            "principal_pesos": 25000.0,
            "monthly_interest_rate_percent": 10.0,
            "assumed_interest_months": 2,
            "term_installments_count": 8,
            "start_date": start_iso,
            "first_payment_date": first_pay_iso,
        }

        barrier = Barrier(2)

        def submit():
            with TestClient(main.app, base_url="http://localhost", cookies=dict(client.cookies)) as caller:
                barrier.wait(timeout=10)
                response = caller.post("/api/loans", json=payload, headers=headers)
                assert response.status_code == 200, response.text
                return response.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            results = [f.result(timeout=30) for f in futures]
        assert sorted(r["idempotent_replay"] for r in results) == [False, True]
        loan_id = results[0]["loan"]["id"]
        assert results[1]["loan"]["id"] == loan_id

        with pytest.raises(DBAPIError, match="Immutable loan contractual snapshot"):
            db_raw = SessionLocal()
            try:
                db_raw.execute(text("UPDATE loans SET principal_cents = 999999 WHERE id = :lid"), {"lid": loan_id})
                db_raw.commit()
            finally:
                db_raw.close()
    finally:
        client.close()


# --- TEST 7: SIMULATOR PAYMENT FREQUENCIES (WEEKLY DEFAULT, MONTHLY 0% & >0%, BIWEEKLY) ---
def test_07_simulator_payment_frequencies_weekly_biweekly_monthly_and_zero_rate(stage3_env):
    SessionLocal = stage3_env["SessionLocal"]
    client, headers, _, _ = _create_user_and_login(
        SessionLocal, role="OWNER_ADMIN", email="sim_freq@nura.crm"
    )

    try:
        # 1. Default payment_frequency ("weekly") preserves 100% pure-LENDING arithmetic
        r_weekly_default = client.post(
            "/api/loans/simulate",
            json={
                "principal_pesos": 50000.0,
                "monthly_interest_rate_percent": 10.0,
                "assumed_interest_months": 4,
                "start_date": "2026-12-06",
            },
            headers=headers,
        )
        assert r_weekly_default.status_code == 200, r_weekly_default.text
        dw = r_weekly_default.json()
        assert dw["payment_frequency"] == "weekly"
        assert dw["installments_count"] == 16
        assert dw["first_payment_date"] == "2026-12-13"  # +7 days
        assert dw["regular_installment_cents"] == 437500
        assert dw["total_interest_cents"] == 2000000
        assert dw["total_repayment_cents"] == 7000000
        assert len(dw["schedule"]) == 16
        assert dw["schedule"][1]["due_date"] == "2026-12-20"
        assert dw["schedule"][-1]["ending_principal_cents"] == 0

        # 2. Monthly with 36 months and 0% monthly rate (no zero-division, cent-exact)
        for method in ("FLAT_ORIGINAL_PRINCIPAL", "DECLINING_BALANCE"):
            r_m36_zero = client.post(
                "/api/loans/simulate",
                json={
                    "principal_pesos": 50000.0,
                    "monthly_interest_rate_percent": 0.0,
                    "assumed_interest_months": 36,
                    "payment_frequency": "monthly",
                    "start_date": "2026-12-06",
                    "interest_calculation_method": method,
                },
                headers=headers,
            )
            assert r_m36_zero.status_code == 200, r_m36_zero.text
            dm0 = r_m36_zero.json()
            assert dm0["payment_frequency"] == "monthly"
            assert dm0["installments_count"] == 36
            assert dm0["first_payment_date"] == "2027-01-06"  # +1 month
            assert dm0["maturity_date"] == "2029-12-06"       # 36 monthly steps
            assert dm0["total_interest_cents"] == 0
            assert dm0["total_repayment_cents"] == 5000000
            assert len(dm0["schedule"]) == 36
            assert sum(row["principal_due_cents"] for row in dm0["schedule"]) == 5000000
            assert sum(row["interest_due_cents"] for row in dm0["schedule"]) == 0
            assert sum(row["scheduled_payment_cents"] for row in dm0["schedule"]) == 5000000
            assert dm0["schedule"][-1]["ending_principal_cents"] == 0
            assert dm0["schedule"][0]["due_date"] == "2027-01-06"
            assert dm0["schedule"][1]["due_date"] == "2027-02-06"
            assert dm0["schedule"][11]["due_date"] == "2027-12-06"

        # 3. Monthly with rate > 0% (12 months FLAT & DECLINING_BALANCE + Jan 31 end-of-month clamp)
        r_m12_flat = client.post(
            "/api/loans/simulate",
            json={
                "principal_pesos": 12000.0,
                "monthly_interest_rate_percent": 2.0,
                "assumed_interest_months": 12,
                "payment_frequency": "monthly",
                "start_date": "2026-01-31",
                "interest_calculation_method": "FLAT_ORIGINAL_PRINCIPAL",
            },
            headers=headers,
        )
        assert r_m12_flat.status_code == 200, r_m12_flat.text
        dm12 = r_m12_flat.json()
        assert dm12["installments_count"] == 12
        assert dm12["first_payment_date"] == "2026-02-28"  # Jan 31 + 1 month clamped
        assert dm12["total_interest_cents"] == 288000      # 24000/mo * 12
        assert dm12["total_repayment_cents"] == 1488000
        assert dm12["regular_installment_cents"] == 124000
        assert dm12["schedule"][-1]["ending_principal_cents"] == 0

        r_m12_dec = client.post(
            "/api/loans/simulate",
            json={
                "principal_pesos": 12000.0,
                "monthly_interest_rate_percent": 2.0,
                "assumed_interest_months": 12,
                "payment_frequency": "monthly",
                "start_date": "2026-01-31",
                "interest_calculation_method": "DECLINING_BALANCE",
            },
            headers=headers,
        )
        assert r_m12_dec.status_code == 200, r_m12_dec.text
        dm12d = r_m12_dec.json()
        assert dm12d["installments_count"] == 12
        assert dm12d["total_interest_cents"] > 0
        assert dm12d["total_interest_cents"] < dm12["total_interest_cents"]
        assert sum(r["principal_due_cents"] for r in dm12d["schedule"]) == 1200000
        assert dm12d["schedule"][-1]["ending_principal_cents"] == 0

        # 4. Biweekly (2 payments per month, 15-day intervals, default +15 days first payment)
        r_bi = client.post(
            "/api/loans/simulate",
            json={
                "principal_pesos": 24000.0,
                "monthly_interest_rate_percent": 3.0,
                "assumed_interest_months": 6,
                "payment_frequency": "biweekly",
                "start_date": "2026-12-01",
            },
            headers=headers,
        )
        assert r_bi.status_code == 200, r_bi.text
        dbi = r_bi.json()
        assert dbi["payment_frequency"] == "biweekly"
        assert dbi["installments_count"] == 12
        assert dbi["first_payment_date"] == "2026-12-16"  # +15 days
        assert dbi["schedule"][1]["due_date"] == "2026-12-31"  # +15 days
        assert sum(r["principal_due_cents"] for r in dbi["schedule"]) == 2400000
        assert dbi["total_interest_cents"] == 432000  # 72000/mo * 6
        assert dbi["schedule"][-1]["ending_principal_cents"] == 0

        # 5. Invalid payment_frequency -> 422
        r_bad = client.post(
            "/api/loans/simulate",
            json={"principal_pesos": 10000.0, "payment_frequency": "daily"},
            headers=headers,
        )
        assert r_bad.status_code == 422
    finally:
        client.close()


def _financial_snapshot(session_factory, loan_id):
    """Read persisted balances and all schedule fields in a fresh session."""
    from models import LoanInstallmentModel, LoanModel

    with session_factory() as db:
        loan = db.get(LoanModel, loan_id)
        balances = {col.name: getattr(loan, col.name) for col in LoanModel.__table__.columns
                    if col.name.endswith("_cents") or col.name == "status"}
        rows = (db.query(LoanInstallmentModel).filter_by(loan_id=loan_id)
                .order_by(LoanInstallmentModel.installment_number).all())
        assert len(rows) == 16
        return balances, [dict((col.name, getattr(row, col.name))
                               for col in LoanInstallmentModel.__table__.columns) for row in rows]


@pytest.mark.parametrize("partials,settlement,rebate", [
    ((), 5_000_000, 2_000_000),
    # One full installment and 12,501 cents toward the next installment's interest.
    ((200_000, 250_001), 4_687_500, 1_862_499),
])
def test_early_payoff_reversal(stage3_env, monkeypatch, partials, settlement, rebate):
    from models import LoanPaymentModel
    from routers import loans

    sessions = stage3_env["SessionLocal"]
    key = f"rebate-{len(partials)}"
    client, headers, tenant, owner = _create_user_and_login(sessions, email=f"{key}@example.org")

    def post(path, payload, expected=200):
        response = client.post("/api/loans" + path, headers=headers, json=payload)
        assert response.status_code == expected, response.text
        return response.json()

    def payment_state():
        with sessions() as db:
            return db.get(LoanPaymentModel, payment_id).status

    try:
        customer = _seed_customer(sessions, tenant, owner, f"CUST-{key}", "Test", f"555111222{len(partials)}")
        today = main.get_local_day_bounds_utc()[-1]
        loan_id = post("", {
            "customer_id": customer, "product_name": "Personal Loan",
            "idempotency_key": key + "-draft", "principal_pesos": 50000,
            "monthly_interest_rate_percent": 10, "assumed_interest_months": 4,
            "term_installments_count": 16, "start_date": today.isoformat(),
            "first_payment_date": (today + timedelta(days=7)).isoformat(),
        })["loan"]["id"]
        post(f"/{loan_id}/approve", {"approval_notes": "OK"})
        post(f"/{loan_id}/activate", {
            "confirm_disbursement": True, "disbursement_method": "SPEI_TRANSFER",
            "disbursement_reference": key + "-transfer",
        })
        path = f"/{loan_id}/payments"
        prior_ids = []
        for i, amount in enumerate(partials):
            prior_ids.append(post(path, {
                "amount_cents": amount, "payment_method": "CASH_RECEIPT",
                "idempotency_key": f"{key}-partial-{i}",
            })["payment"]["id"])

        before = _financial_snapshot(sessions, loan_id)
        assert before[0]["remaining_contract_total_cents"] == settlement + rebate
        assert before[0]["remaining_contractual_interest_cents"] == rebate
        assert before[0]["status"] == "ACTIVE"
        payload = {"payment_method": "CASH_RECEIPT", "apply_early_payoff_rebate": True,
                   "idempotency_key": key + "-payoff", "amount_cents": settlement}
        post(path, dict(payload, amount_cents=settlement - 1, idempotency_key=key + "-short"), 422)
        assert _financial_snapshot(sessions, loan_id) == before
        if not partials:
            operator, op_headers, _, _ = _create_user_and_login(
                sessions, role="OPERATIONS_OFFICER", email="rebate-ops@example.org")
            try:
                denied = operator.post("/api/loans" + path, json=payload, headers=op_headers)
                assert denied.status_code == 403
                assert _financial_snapshot(sessions, loan_id) == before
            finally:
                operator.close()
        result = post(path, payload)
        payment_id = result["payment"]["id"]
        assert result["loan"]["contract_repayment_cents"] == 7_000_000
        assert result["loan"]["total_repayment_cents"] == settlement + sum(partials)
        assert result["payment"]["amount_cents"] == settlement
        replay = post(path, payload)
        assert replay["idempotent_replay"] and replay["payment"]["id"] == payment_id
        paid = _financial_snapshot(sessions, loan_id)
        assert paid[0]["status"] == "PAID_OFF"
        assert paid[0]["total_interest_cents"] == 2_000_000
        assert paid[0]["total_repayment_cents"] == 7_000_000
        assert paid[0]["amount_paid_cents"] == sum(partials) + settlement
        assert paid[0]["waived_interest_cents"] == rebate
        assert sum(row["waived_interest_cents"] for row in paid[1]) == rebate
        for orig, final in zip(before[1], paid[1]):
            for field in ("scheduled_payment_cents", "interest_due_cents", "principal_due_cents"):
                assert orig[field] == final[field]
        assert paid[0]["remaining_contract_total_cents"] == 0
        assert all(row["remaining_amount_cents"] == 0 for row in paid[1])
        reason = {"reversal_reason": "Test correction"}
        reverse = f"{path}/{payment_id}/reverse"
        if prior_ids:
            post(f"{path}/{prior_ids[-1]}/reverse", reason, 409)
            assert _financial_snapshot(sessions, loan_id) == paid

        # Fail after the allocation reversal to verify transaction rollback.
        with monkeypatch.context() as patch:
            def invalid_detail(raw):
                raise ValueError("synthetic invalid rebate")
            patch.setattr(loans, "parse_rebate_detail", invalid_detail)
            assert post(reverse, reason, 500) == {"detail": "Reversal failed."}
        assert payment_state() == "POSTED"
        assert _financial_snapshot(sessions, loan_id) == paid

        post(reverse, reason)
        assert payment_state() == "REVERSED"
        assert _financial_snapshot(sessions, loan_id) == before
        post(reverse, reason, 409)
        assert _financial_snapshot(sessions, loan_id) == before

        # On the first due date the accrued installment interest remains payable.
        if not partials:
            bounds = main.get_local_day_bounds_utc()
            monkeypatch.setattr(loans, "get_local_day_bounds_utc",
                                lambda: (*bounds[:-1], today + timedelta(days=7)))
            due = post(path, dict(payload, amount_cents=5_125_000, idempotency_key=key + "-due"))
            assert due["loan"]["waived_interest_cents"] == 1_875_000
            assert due["payment"]["interest_applied_cents"] == 125_000
            post(f"{path}/{due['payment']['id']}/reverse", reason)
            assert _financial_snapshot(sessions, loan_id) == before
    finally:
        client.close()
