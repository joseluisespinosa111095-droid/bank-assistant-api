from io import BytesIO

import pytest

from scripts import check_health


class Response(BytesIO):
    status = 200

    def geturl(self):
        return check_health.URL


@pytest.mark.parametrize("body", [
    b'{"status":"healthy","database":"disconnected"}', b'{}', b'null', b'bad json',
])
def test_bad_health_fails_after_three_attempts(monkeypatch, body):
    monkeypatch.setattr(check_health.urllib.request, "urlopen", lambda *a, **k: Response(body))
    delays = []
    monkeypatch.setattr(check_health.time, "sleep", delays.append)
    assert check_health.main() == 1
    assert delays == [10, 10]


def test_probe_recovers_after_timeout(monkeypatch):
    calls = []

    def get(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise TimeoutError
        return Response(b'{"status":"healthy","database":"connected"}')

    monkeypatch.setattr(check_health.urllib.request, "urlopen", get)
    monkeypatch.setattr(check_health.time, "sleep", lambda _: None)
    assert check_health.main() == 0
    assert calls == [check_health.URL] * 2
