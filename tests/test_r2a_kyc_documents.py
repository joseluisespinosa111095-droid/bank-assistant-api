"""R2A Safety Net Tests: Customer KYC Documents (`routers/customers.py` + `DocumentUploadSizeGuard`).

100% isolated on ephemeral SQLite databases in tmp_path / tmp_path_factory.
Covers:
- Full KYC lifecycle: upload (PDF, PNG, JPEG, WEBP) -> list -> download (exact bytes & security headers) -> soft-delete -> 404.
- Security validations: empty file (0B -> 422), >10 MB (413 middleware + 422 read_upload_limited),
  invalid document_type (422), MIME spoofing (422), filename path traversal sanitization.
- RBAC matrix across OWNER_ADMIN, CREDIT_ADVISOR, SALES_AGENT, OPERATIONS_OFFICER.
- Strict cross-tenant isolation (404 across all 4 endpoints) and AuditLogModel events.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ["ENVIRONMENT"] = "development"
os.environ["RENDER"] = "false"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-secret-key-at-least-32-chars-long-abc123")

import main
from models import AuditLogModel, CustomerModel, TenantModel, TenantModuleModel, UserModel
from services.modules import ensure_tenant_sequences_for_modules

VALID_PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
VALID_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
VALID_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
VALID_WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 \x18\x00\x00\x00test-webp-payload"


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


@pytest.fixture(scope="module")
def kyc_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("r2a_kyc_template")
    tmpl_db = tmpl_dir / "template.db"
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
def kyc_env(kyc_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "kyc_case.db"
    shutil.copy2(kyc_template_db, db_file)

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        t_b = TenantModel(name="Tenant B KYC", slug="tenant-b-kyc", is_active=True)
        db.add(t_b)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE"])

        users = [
            UserModel(tenant_id=t_a.id, email="owner@a.nura.io", full_name="Owner A", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True),
            UserModel(tenant_id=t_a.id, email="advisor@a.nura.io", full_name="Advisor A", password_hash=pw_hash, role="CREDIT_ADVISOR", is_superadmin=False, is_active=True),
            UserModel(tenant_id=t_a.id, email="sales@a.nura.io", full_name="Sales A", password_hash=pw_hash, role="SALES_AGENT", is_superadmin=False, is_active=True),
            UserModel(tenant_id=t_a.id, email="ops@a.nura.io", full_name="Ops A", password_hash=pw_hash, role="OPERATIONS_OFFICER", is_superadmin=False, is_active=True),
            UserModel(tenant_id=t_b.id, email="owner@b.nura.io", full_name="Owner B", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True),
        ]
        db.add_all(users)
        db.flush()

        cust_a = CustomerModel(
            tenant_id=t_a.id,
            customer_number="CUST-00001",
            entity_type="INDIVIDUAL",
            status="ACTIVE",
            verification_status="PENDING_VERIFICATION",
            full_legal_name="Ana García",
            first_name="Ana",
            last_name="García",
            phone_primary="5511001101",
            phone_primary_normalized="5511001101",
            owner_user_id=users[0].id,
            created_by_user_id=users[0].id,
        )
        cust_b = CustomerModel(
            tenant_id=t_b.id,
            customer_number="CUST-00001",
            entity_type="INDIVIDUAL",
            status="ACTIVE",
            verification_status="PENDING_VERIFICATION",
            full_legal_name="Bruno Díaz",
            first_name="Bruno",
            last_name="Díaz",
            phone_primary="5522002202",
            phone_primary_normalized="5522002202",
            owner_user_id=users[4].id,
            created_by_user_id=users[4].id,
        )
        db.add_all([cust_a, cust_b])
        db.commit()
        ids = {"tenant_a": t_a.id, "tenant_b": t_b.id, "cust_a": cust_a.id, "cust_b": cust_b.id}
    finally:
        db.close()

    def _override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    prev_override = main.app.dependency_overrides.get(main.get_db)
    main.app.dependency_overrides[main.get_db] = _override_get_db
    try:
        yield {"SessionLocal": SessionLocal, **ids}
    finally:
        if prev_override is None:
            main.app.dependency_overrides.pop(main.get_db, None)
        else:
            main.app.dependency_overrides[main.get_db] = prev_override
        eng.dispose()


def _login(email: str) -> tuple[TestClient, dict]:
    client = TestClient(main.app, base_url="http://localhost:8000")
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    )
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "Origin": "http://localhost:8000"}


def test_01_kyc_full_lifecycle_all_valid_formats_headers_and_audit(kyc_env):
    client, hdr = _login("owner@a.nura.io")
    cid = kyc_env["cust_a"]

    samples = [
        ("INE_ID", "ine_front.pdf", VALID_PDF, "application/pdf"),
        ("PROOF_OF_ADDRESS", "recibo.png", VALID_PNG, "image/png"),
        ("BANK_STATEMENT", "estado.jpg", VALID_JPEG, "image/jpeg"),
        ("SIGNED_CONTRACT", "contrato.webp", VALID_WEBP, "image/webp"),
    ]
    uploaded_ids = []
    for doc_type, fname, raw_bytes, mime in samples:
        r_up = client.post(
            f"/api/customers/{cid}/documents",
            data={"document_type": doc_type},
            files={"file": (fname, raw_bytes, mime)},
            headers=hdr,
        )
        assert r_up.status_code == 200, f"Upload failed for {fname}: {r_up.text}"
        body = r_up.json()
        assert body["document_type"] == doc_type
        assert body["original_filename"] == fname
        assert body["file_size_bytes"] == len(raw_bytes)
        uploaded_ids.append((body["id"], fname, raw_bytes, mime))

    # List returns all 4 active documents
    r_list = client.get(f"/api/customers/{cid}/documents")
    assert r_list.status_code == 200
    docs = r_list.json()
    assert len(docs) == 4
    assert {d["id"] for d in docs} == {u[0] for u in uploaded_ids}

    # Download verifies exact bytes and security headers
    first_id, first_name, first_bytes, first_mime = uploaded_ids[0]
    r_dl = client.get(f"/api/customers/{cid}/documents/{first_id}/download")
    assert r_dl.status_code == 200
    assert r_dl.content == first_bytes
    assert r_dl.headers["content-type"].startswith(first_mime)
    assert r_dl.headers.get("x-content-type-options") == "nosniff"
    assert r_dl.headers.get("cache-control") == "private, no-store"
    assert f'filename="{first_name}"' in r_dl.headers.get("content-disposition", "")

    # Soft-delete removes document from list and blocks subsequent download with 404
    r_del = client.delete(f"/api/customers/{cid}/documents/{first_id}", headers=hdr)
    assert r_del.status_code == 200, r_del.text

    r_list_after = client.get(f"/api/customers/{cid}/documents")
    assert r_list_after.status_code == 200
    assert first_id not in {d["id"] for d in r_list_after.json()}
    assert len(r_list_after.json()) == 3

    r_dl_deleted = client.get(f"/api/customers/{cid}/documents/{first_id}/download")
    assert r_dl_deleted.status_code == 404

    # Verify AuditLogModel recorded upload, download, and delete events
    db = kyc_env["SessionLocal"]()
    try:
        events = [
            e.event_type
            for e in db.query(AuditLogModel)
            .filter(
                AuditLogModel.tenant_id == kyc_env["tenant_a"],
                AuditLogModel.resource_type == "document",
            )
            .all()
        ]
        assert events.count("CUSTOMER_DOCUMENT_UPLOADED") == 4
        assert "CUSTOMER_DOCUMENT_DOWNLOADED" in events
        assert "CUSTOMER_DOCUMENT_DELETED" in events
    finally:
        db.close()


def test_02_kyc_security_validations_size_spoofing_and_path_traversal(kyc_env):
    client, hdr = _login("owner@a.nura.io")
    cid = kyc_env["cust_a"]

    # 1. Empty file (0 bytes) -> 422
    r_empty = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
        headers=hdr,
    )
    assert r_empty.status_code == 422, r_empty.text

    # 2. Invalid document_type -> 422
    r_bad_type = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "PASSPORT_INVALID"},
        files={"file": ("doc.pdf", VALID_PDF, "application/pdf")},
        headers=hdr,
    )
    assert r_bad_type.status_code == 422, r_bad_type.text

    # 3. MIME spoofing: HTML/JS script declared as application/pdf -> 422
    r_spoof = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("evil.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
        headers=hdr,
    )
    assert r_spoof.status_code == 422, r_spoof.text

    # 4. Disallowed Content-Type header -> 422
    r_bad_mime = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "OTHER"},
        files={"file": ("script.js", b"console.log(1)", "application/javascript")},
        headers=hdr,
    )
    assert r_bad_mime.status_code == 422, r_bad_mime.text

    # 5a. Over 10 MB + 512 KB overhead -> DocumentUploadSizeGuard rejects with 413
    oversized_middleware = b"%PDF-" + (b"A" * (10 * 1024 * 1024 + 600 * 1024))
    r_413 = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("huge.pdf", oversized_middleware, "application/pdf")},
        headers=hdr,
    )
    assert r_413.status_code == 413, r_413.text

    # 5b. Over 10 MB but under middleware overhead -> read_upload_limited rejects with 422
    oversized_stream = b"%PDF-" + (b"B" * (10 * 1024 * 1024 + 1024))
    r_422_size = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("just_over_10mb.pdf", oversized_stream, "application/pdf")},
        headers=hdr,
    )
    assert r_422_size.status_code == 422, r_422_size.text

    # 6. Filename path traversal sanitization (../../evil.pdf -> evil.pdf)
    r_trav = client.post(
        f"/api/customers/{cid}/documents",
        data={"document_type": "OTHER"},
        files={"file": ("../../etc/evil.pdf", VALID_PDF, "application/pdf")},
        headers=hdr,
    )
    assert r_trav.status_code == 200, r_trav.text
    assert r_trav.json()["original_filename"] == "evil.pdf"
    doc_id = r_trav.json()["id"]
    r_dl = client.get(f"/api/customers/{cid}/documents/{doc_id}/download")
    assert r_dl.status_code == 200
    cd = r_dl.headers.get("content-disposition", "")
    assert ".." not in cd and 'filename="evil.pdf"' in cd


def test_03_kyc_rbac_matrix_and_cross_tenant_isolation(kyc_env):
    cid_a = kyc_env["cust_a"]
    cid_b = kyc_env["cust_b"]

    c_owner, h_owner = _login("owner@a.nura.io")
    c_advisor, h_advisor = _login("advisor@a.nura.io")
    c_sales, h_sales = _login("sales@a.nura.io")
    c_ops, h_ops = _login("ops@a.nura.io")
    c_b, h_b = _login("owner@b.nura.io")

    # OPERATIONS_OFFICER: blocked 403 on POST upload
    r_ops_up = c_ops.post(
        f"/api/customers/{cid_a}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("ops.pdf", VALID_PDF, "application/pdf")},
        headers=h_ops,
    )
    assert r_ops_up.status_code == 403

    # SALES_AGENT: allowed on POST upload and GET list/download, blocked 403 on DELETE
    r_sales_up = c_sales.post(
        f"/api/customers/{cid_a}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("sales.pdf", VALID_PDF, "application/pdf")},
        headers=h_sales,
    )
    assert r_sales_up.status_code == 200, r_sales_up.text
    doc_sales_id = r_sales_up.json()["id"]

    assert c_sales.get(f"/api/customers/{cid_a}/documents").status_code == 200
    assert c_sales.get(f"/api/customers/{cid_a}/documents/{doc_sales_id}/download").status_code == 200
    assert c_sales.delete(f"/api/customers/{cid_a}/documents/{doc_sales_id}", headers=h_sales).status_code == 403

    # OPERATIONS_OFFICER: allowed on GET list & download, blocked 403 on DELETE
    assert c_ops.get(f"/api/customers/{cid_a}/documents").status_code == 200
    assert c_ops.get(f"/api/customers/{cid_a}/documents/{doc_sales_id}/download").status_code == 200
    assert c_ops.delete(f"/api/customers/{cid_a}/documents/{doc_sales_id}", headers=h_ops).status_code == 403

    # CREDIT_ADVISOR: allowed on all 4 endpoints (upload, list, download, delete)
    r_adv_up = c_advisor.post(
        f"/api/customers/{cid_a}/documents",
        data={"document_type": "BANK_STATEMENT"},
        files={"file": ("adv.pdf", VALID_PDF, "application/pdf")},
        headers=h_advisor,
    )
    assert r_adv_up.status_code == 200, r_adv_up.text
    doc_adv_id = r_adv_up.json()["id"]
    assert c_advisor.get(f"/api/customers/{cid_a}/documents").status_code == 200
    assert c_advisor.get(f"/api/customers/{cid_a}/documents/{doc_adv_id}/download").status_code == 200
    assert c_advisor.delete(f"/api/customers/{cid_a}/documents/{doc_adv_id}", headers=h_advisor).status_code == 200

    # Cross-tenant isolation: Tenant B receives 404 on ALL 4 endpoints targeting Tenant A's customer/document
    assert c_b.post(
        f"/api/customers/{cid_a}/documents",
        data={"document_type": "INE_ID"},
        files={"file": ("cross.pdf", VALID_PDF, "application/pdf")},
        headers=h_b,
    ).status_code == 404
    assert c_b.get(f"/api/customers/{cid_a}/documents").status_code == 404
    assert c_b.get(f"/api/customers/{cid_a}/documents/{doc_sales_id}/download").status_code == 404
    assert c_b.delete(f"/api/customers/{cid_a}/documents/{doc_sales_id}", headers=h_b).status_code == 404

    # Tenant A cannot touch Tenant B's customer either
    assert c_owner.get(f"/api/customers/{cid_b}/documents").status_code == 404
