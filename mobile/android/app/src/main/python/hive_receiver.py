"""Minimal Hive event receiver for the local phone node.

This endpoint is intentionally limited to signed wisdom_snapshot events. The
desktop Hive outbox can POST to /hive/sync/event with the standard event
envelope; the payload is verified by the existing trust-pinned snapshot
importer before any database write occurs.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

_MAX_BODY = 4_000_000
_server = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/hive/sync/event":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > _MAX_BODY:
                raise ValueError("invalid body size")
            event = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception as exc:
            self._json(400, {"ok": False, "error": str(exc)})
            return
        if str(event.get("aggregate_type") or "") != "wisdom_snapshot":
            self._json(200, {"ok": True, "ignored": True,
                             "aggregate_type": event.get("aggregate_type") or ""})
            return
        from local_core import receive_hive_event
        try:
            result = receive_hive_event(event)
        except Exception as exc:
            self._json(400, {"ok": False, "error": str(exc)})
            return
        self._json(200, result)


def start():
    global _server
    if _server is not None:
        return
    _server = ThreadingHTTPServer(("0.0.0.0", 8766), Handler)
    threading.Thread(target=_server.serve_forever, daemon=True).start()
