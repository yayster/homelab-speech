from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from typing import Callable

TCPServer.allow_reuse_address = True

LOG = logging.getLogger(__name__)


class HealthServer:
    def __init__(
        self,
        host: str,
        port: int,
        status_provider: Callable[[], dict],
        metrics_provider: Callable[[], str] | None = None,
    ):
        self.host = host
        self.port = port
        self.status_provider = status_provider
        self.metrics_provider = metrics_provider
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        provider = self.status_provider
        metrics_provider = self.metrics_provider

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path in ("/metrics",):
                    if metrics_provider is None:
                        self.send_response(404)
                        self.end_headers()
                        return
                    body = metrics_provider().encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if self.path not in ("/health", "/healthz", "/"):
                    self.send_response(404)
                    self.end_headers()
                    return

                payload = provider()
                body = json.dumps(payload, default=str).encode("utf-8")
                code = 200 if payload.get("status") == "ok" else 503
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):  # noqa: A003
                return

        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        LOG.info("health server listening on %s:%s", self.host, self.port)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
        self._server = None
        self._thread = None


def build_status(
    *,
    last_success_at: datetime | None,
    last_error: str | None,
    announcements_total: int,
    announcements_failed: int,
    last_generated_text: str | None,
    db_status: dict | None,
    settings_summary: dict,
) -> dict:
    status = "ok" if last_success_at and not last_error else "degraded"
    if announcements_total > 0 and announcements_failed == announcements_total:
        status = "error"
    return {
        "status": status,
        "service": "announce-service",
        "last_success_at": last_success_at.isoformat() if last_success_at else None,
        "last_error": last_error,
        "last_generated_text": last_generated_text,
        "announcements_total": announcements_total,
        "announcements_failed": announcements_failed,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "database": db_status,
        "config": settings_summary,
    }