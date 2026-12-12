from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .workbench import Workbench


ROUTES = (
    {"method": "GET", "path": "/healthz"},
    {"method": "GET", "path": "/routes"},
    {"method": "POST", "path": "/v1/readings"},
    {"method": "GET", "path": "/v1/diagnosis"},
    {"method": "GET", "path": "/v1/reviews"},
    {"method": "POST", "path": "/v1/permits"},
    {"method": "GET", "path": "/v1/permits"},
    {"method": "GET", "path": "/v1/reservations"},
    {"method": "GET", "path": "/v1/policy"},
    {"method": "POST", "path": "/v1/policy"},
    {"method": "POST", "path": "/v1/outlet/release"},
    {"method": "POST", "path": "/v1/outlet/preflight"},
    {"method": "GET", "path": "/v1/receipts"},
)


def _query_value(target: str, name: str) -> str:
    values = parse_qs(urlparse(target).query).get(name, [])
    if not values:
        raise ValueError(f"missing-query:{name}")
    return values[0]


def handle_api(
    workbench: Workbench,
    method: str,
    target: str,
    payload: dict | None = None,
) -> tuple[int, dict]:
    path = urlparse(target).path
    body = payload or {}
    try:
        if method == "GET" and path == "/healthz":
            return 200, {"status": "ok", "service": "nhwatch"}
        if method == "GET" and path == "/routes":
            return 200, {"routes": list(ROUTES)}
        if method == "POST" and path == "/v1/readings":
            return 200, workbench.ingest(body["readings"])
        if method == "GET" and path == "/v1/diagnosis":
            return 200, workbench.diagnose(_query_value(target, "batch_id")).payload()
        if method == "GET" and path == "/v1/reviews":
            return 200, workbench.review(_query_value(target, "batch_id")).payload()
        if method == "POST" and path == "/v1/permits":
            strategy = body.get("strategy")
            result = workbench.issue(
                str(body["batch_id"]),
                None if strategy is None else str(strategy),
            )
            return (200 if result.issued else 409), result.payload()
        if method == "GET" and path == "/v1/permits":
            batch_id = _query_value(target, "batch_id")
            return 200, {
                "batch_id": batch_id,
                "permits": [item.payload() for item in workbench.permits(batch_id)],
                "reservations": [
                    item.payload() for item in workbench.reservations(batch_id)
                ],
            }
        if method == "GET" and path == "/v1/reservations":
            batch_id = _query_value(target, "batch_id")
            return 200, {
                "batch_id": batch_id,
                "reservations": [
                    item.payload() for item in workbench.reservations(batch_id)
                ],
            }
        if method == "GET" and path == "/v1/policy":
            return 200, workbench.policy()
        if method == "POST" and path == "/v1/policy":
            return 200, workbench.select_strategy(str(body["strategy"]))
        if method == "POST" and path == "/v1/outlet/release":
            result = workbench.dispatch(body)
            return (200 if result.accepted else 409), result.payload()
        if method == "POST" and path == "/v1/outlet/preflight":
            from .outlet_dispatch import DispatchRequest, dispatch_preflight

            request = DispatchRequest.parse(body)
            return 200, dispatch_preflight(workbench.ledger, request)
        if method == "GET" and path == "/v1/receipts":
            batch_id = _query_value(target, "batch_id")
            return 200, {
                "batch_id": batch_id,
                "receipts": [item.payload() for item in workbench.receipts(batch_id)],
            }
        return 404, {"error": "not-found", "path": path}
    except (KeyError, TypeError, ValueError) as exc:
        return 400, {"error": str(exc)}


def make_server(
    workbench: Workbench,
    port: int = 24605,
    host: str = "127.0.0.1",
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "NHWatch/1.1"

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def _dispatch(self, method: str) -> None:
            payload = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send(400, {"error": "invalid-json"})
                    return
                if not isinstance(payload, dict):
                    self._send(400, {"error": "json-object-required"})
                    return
            status, response = handle_api(workbench, method, self.path, payload)
            self._send(status, response)

        def _send(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    return ThreadingHTTPServer((host, int(port)), Handler)
