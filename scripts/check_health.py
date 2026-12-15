"""Read-only production probe for the scheduled GitHub Actions run."""
import json
import sys
import time
import urllib.request

URL = "https://bank-assistant-api.onrender.com/api/health"


def probe():
    start = time.monotonic()
    with urllib.request.urlopen(URL, timeout=12) as response:
        if response.status != 200 or response.geturl() != URL:
            raise ValueError("unexpected HTTP response")
        data = json.loads(response.read(8192))
        if not isinstance(data, dict) or data.get("status") != "healthy" or data.get("database") != "connected":
            raise ValueError("unhealthy application or database")
    return time.monotonic() - start


def main():
    for attempt in range(1, 4):
        try:
            seconds = probe()
        except (OSError, ValueError) as error:
            print(f"Attempt {attempt} failed ({type(error).__name__})", file=sys.stderr)
        else:
            print(f"NURA healthy in {seconds:.2f}s")
            return 0
        if attempt < 3:
            time.sleep(10)
    print("::error::NURA health check failed three times. Check Render service and PostgreSQL.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
