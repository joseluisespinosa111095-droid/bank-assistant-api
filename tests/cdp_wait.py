"""Readiness check shared by the headless Chrome integration tests."""
import json
import time
import urllib.request


def wait_for_page(proc, port, timeout=20):
    deadline = time.monotonic() + timeout
    last = "no response"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"Chrome exited before CDP was ready (status {proc.returncode})")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as response:
                tabs = json.load(response)
            for tab in tabs:
                if tab.get("type") == "page" and tab.get("webSocketDebuggerUrl"):
                    return tab["webSocketDebuggerUrl"]
            last = "no page target"
        except (OSError, ValueError) as exc:
            last = type(exc).__name__
        # Chrome can serve a successful but empty target list during startup.
        time.sleep(0.15)
    raise AssertionError(f"Chrome CDP did not expose a page in {timeout}s ({last})")
