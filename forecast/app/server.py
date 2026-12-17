"""Tiny HTTP API (standard library only).

    GET /health    liveness + database reachability (no auth; used by Docker's HEALTHCHECK)
    GET /forecast  full report as JSON (needs the X-Forecast-Token header)

The container is on the private Docker network only; nothing publishes port 8000 to the
internet. The token is a second layer in case that ever changes.
"""
from __future__ import annotations

import hmac
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config, repo
from .service import Cache, compute

CFG = config.load()
CACHE = Cache(CFG.cache_seconds)


def authorized(sent: str | None, expected: str) -> bool:
    return not expected or hmac.compare_digest((sent or "").encode(), expected.encode())


class Handler(BaseHTTPRequestHandler):
    server_version = "StockSpotForecast"

    def log_message(self, fmt, *args):
        sys.stdout.write("%s %s\n" % (self.address_string(), fmt % args))
        sys.stdout.flush()

    def _send(self, code: int, obj: dict):
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            try:
                conn = repo.connect(CFG)
                with conn.cursor() as c:
                    c.execute("SELECT 1")
                conn.close()
                return self._send(200, {"status": "ok"})
            except Exception as exc:  # noqa: BLE001
                print("health check failed:", type(exc).__name__, file=sys.stderr)
                return self._send(503, {"status": "database unreachable"})
        if path == "/forecast":
            if not authorized(self.headers.get("X-Forecast-Token"), CFG.token):
                return self._send(401, {"error": "unauthorized"})
            try:
                return self._send(200, CACHE.get(lambda: compute(CFG)))
            except Exception as exc:  # noqa: BLE001
                print("forecast failed:", repr(exc), file=sys.stderr)
                return self._send(500, {"error": "forecast failed"})
        return self._send(404, {"error": "not found"})


def main():
    if not CFG.token:
        print("WARNING: FORECAST_TOKEN is empty; /forecast is not authenticated.", file=sys.stderr)
    srv = ThreadingHTTPServer(("0.0.0.0", CFG.port), Handler)
    print(f"forecast service listening on :{CFG.port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
