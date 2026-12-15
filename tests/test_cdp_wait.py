from io import BytesIO
from unittest.mock import Mock, patch

from tests.cdp_wait import wait_for_page


def test_waits_for_page_even_after_successful_empty_response():
    responses = [
        OSError(), BytesIO(b"[]"), BytesIO(b'[{"type":"page"}]'),
        BytesIO(b'[{"type":"page","webSocketDebuggerUrl":"ws://localhost/page"}]'),
    ]
    proc = Mock()
    proc.poll.return_value = None
    with patch("urllib.request.urlopen", side_effect=responses), patch("time.sleep") as sleep:
        assert wait_for_page(proc, 1234) == "ws://localhost/page"
        assert sleep.call_count == 3
