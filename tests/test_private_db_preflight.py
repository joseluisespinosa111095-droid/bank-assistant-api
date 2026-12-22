import pytest

from scripts import check_private_db as preflight


HOST = "dpg-example-a"
URL = f"postgresql+psycopg://role:example-only@{HOST}:5432/sample"


@pytest.mark.parametrize("bad", [
    URL.replace(HOST, HOST + ".oregon-postgres.render.com"),
    URL.replace(HOST, "dpg-other-a"),
    URL.replace("sample", "other"),
    URL + "?host=external",
    URL + "?hostaddr=127.0.0.1",
    URL.replace("5432", "5433"),
    "sqlite:///:memory:",
])
def test_reject_misdirected_connections(bad):
    with pytest.raises(ValueError):
        preflight.check_targets(HOST, [URL, bad])


def test_preflight_comparison_and_redaction(monkeypatch, capsys):
    monkeypatch.setenv("NURA_EXPECTED_INTERNAL_HOST", HOST)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", URL.replace("role:", "migrator:"))
    monkeypatch.setattr(preflight, "probe", lambda url: "same-db")
    assert preflight.main() == 0
    monkeypatch.setattr(preflight, "probe", lambda url: url)
    assert preflight.main() == 1

    def fail(url):
        raise RuntimeError(url)

    monkeypatch.setattr(preflight, "probe", fail)
    assert preflight.main() == 1
    out, err = capsys.readouterr()
    assert "example-only" not in out + err
