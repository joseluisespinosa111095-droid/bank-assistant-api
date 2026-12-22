"""Check response policies on pages, assets and errors without a live server."""
import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "only-disposable-local-security-header-tests")

import main


def assert_policy(response):
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "SAMEORIGIN"
    assert response.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["strict-transport-security"] == "max-age=31536000"


@pytest.mark.parametrize("path,expected", [("/", 200), ("/static/css/app.css", 200), ("/missing", 404)])
def test_headers(path, expected):
    client = TestClient(main.app, base_url="https://localhost")
    try:
        response = client.get(path)
        assert response.status_code == expected
        assert_policy(response)
    finally:
        client.close()


def test_upload_rejection_and_http_policy():
    client = TestClient(main.app, base_url="https://localhost")
    try:
        response = client.post("/api/customers/1/documents", headers={"Content-Length": "999999999"})
        assert response.status_code == 413
        assert_policy(response)
        plain = client.get("http://localhost/", headers={"X-Forwarded-Proto": "https"})
        assert "strict-transport-security" not in plain.headers
    finally:
        client.close()


def test_unhandled_errors_keep_headers_and_hide_internals(monkeypatch):
    def broken_db():
        raise RuntimeError("synthetic database failure")

    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, broken_db)
    client = TestClient(main.app, base_url="https://localhost", raise_server_exceptions=False)
    try:
        response = client.get("/api/health")
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error."}
        assert_policy(response)
    finally:
        client.close()
