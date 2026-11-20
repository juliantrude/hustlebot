"""Preview the cinema view of this checkout with the live state of a running hustlemaster.

    HUSTLE_TOKEN=... uv run python prototypes/cinema_preview.py https://hustle.home.trude.net

Serves `/cinema` and `/cinema.js` from `dashboard/` (read per request, so a reload shows an edit) and forwards
`/api/state` to the given hustlemaster with the token as a bearer. Nothing is written there.
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parent.parent / "dashboard"
FILES = {"/cinema": ("cinema.html", "text/html"), "/cinema.js": ("cinema.js", "text/javascript")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("master", help="base URL of the running hustlemaster")
    parser.add_argument("--port", type=int, default=8779)
    args = parser.parse_args()
    token = os.environ.get("HUSTLE_TOKEN") or sys.exit("set HUSTLE_TOKEN to the hustlemaster's interactive token")
    state_url = args.master.rstrip("/") + "/api/state"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in FILES:
                name, kind = FILES[path]
                return self._send(200, (DASHBOARD / name).read_bytes(), kind)
            if path == "/api/state":
                request = urllib.request.Request(state_url, headers={"Authorization": f"Bearer {token}"})
                try:
                    with urllib.request.urlopen(request, timeout=5) as res:
                        return self._send(200, res.read(), "application/json")
                except Exception as error:  # the view keeps its last picture on any failure
                    return self._send(502, str(error).encode(), "text/plain")
            self._send(404, b"not found", "text/plain")

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_) -> None:
            pass

    print(f"http://127.0.0.1:{args.port}/cinema")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
