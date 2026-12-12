#!/usr/bin/env python3
"""E2E-only HTTP router: reads hit the real DB, writes hit the test DB.

The production application is not modified. The test backend and test web
processes are pointed at this router through environment variables. Safe
HTTP methods are forwarded to the real Supabase stack; unsafe methods are
forwarded to the isolated Supabase stack.

No secret value is logged. The access log records method, path, selected
target and credential class only.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Final

HOST: Final = "127.0.0.1"
PORT: Final = 55430
SAFE_METHODS: Final = frozenset({"GET", "HEAD"})
UNSAFE_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
HOP_BY_HOP: Final = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
CORS_EXEMPT: Final = frozenset(
    {
        "access-control-allow-origin",
        "access-control-allow-methods",
        "access-control-allow-headers",
        "access-control-max-age",
        "vary",
    }
)
DEFAULT_ALLOW_HEADERS: Final = (
    "apikey, authorization, content-type, prefer, x-client-info, "
    "x-supabase-api-version, x-e2e-token"
)
LOG_PATH: Final = os.environ.get("E2E_DB_ROUTER_LOG", "")

REQUIRED_ENV: Final = (
    "E2E_REAL_SUPABASE_URL",
    "E2E_REAL_SUPABASE_SERVICE_KEY",
    "E2E_REAL_SUPABASE_ANON_KEY",
    "E2E_TEST_SUPABASE_URL",
    "E2E_TEST_SUPABASE_SERVICE_KEY",
    "E2E_TEST_SUPABASE_ANON_KEY",
)


class Config:
    def __init__(self) -> None:
        missing = [name for name in REQUIRED_ENV if not os.environ.get(name, "").strip()]
        if missing:
            raise SystemExit("DB_ROUTER_BLOCKED=missing_env:" + ",".join(missing))
        self.read_base = os.environ["E2E_REAL_SUPABASE_URL"].rstrip("/")
        self.write_base = os.environ["E2E_TEST_SUPABASE_URL"].rstrip("/")
        self.keys = {
            "read": {
                "service": os.environ["E2E_REAL_SUPABASE_SERVICE_KEY"],
                "anon": os.environ["E2E_REAL_SUPABASE_ANON_KEY"],
            },
            "write": {
                "service": os.environ["E2E_TEST_SUPABASE_SERVICE_KEY"],
                "anon": os.environ["E2E_TEST_SUPABASE_ANON_KEY"],
            },
        }
        self.known_service_keys = {
            self.keys["read"]["service"],
            self.keys["write"]["service"],
        }
        self.known_anon_keys = {
            self.keys["read"]["anon"],
            self.keys["write"]["anon"],
        }


CONFIG: Config


def _log(line: str) -> None:
    print(line, flush=True)
    if LOG_PATH:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass


def _credential_class(headers) -> str:
    apikey = headers.get("apikey", "")
    if apikey in CONFIG.known_service_keys:
        return "service"
    if apikey in CONFIG.known_anon_keys:
        return "anon"
    return "passthrough"


def _selected_key(target: str, credential: str) -> str:
    bucket = "read" if target == "real" else "write"
    if credential == "service":
        return CONFIG.keys[bucket]["service"]
    if credential == "anon":
        return CONFIG.keys[bucket]["anon"]
    return ""


def _rewrite_headers(headers, target: str, credential: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in headers.items():
        lower = name.lower()
        if lower in HOP_BY_HOP:
            continue
        if lower == "host":
            continue
        if lower in {"apikey", "x-api-key"}:
            continue
        if lower == "authorization" and credential == "service":
            continue
        result[name] = value

    key = _selected_key(target, credential)
    if key:
        result["apikey"] = key
        if credential == "service":
            result["Authorization"] = "Bearer " + key
    return result


class RouterHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StockerProE2EDBRouter/1"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _cors_headers(self) -> dict[str, str]:
        origin = self.headers.get("Origin", "") or "*"
        requested = self.headers.get("Access-Control-Request-Headers", "")
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": requested or DEFAULT_ALLOW_HEADERS,
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        }

    def _send_preflight(self) -> None:
        payload = b""
        self.send_response(204)
        for name, value in self._cors_headers().items():
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _dispatch(self) -> None:
        method = self.command.upper()
        path_with_query = self.path
        path = urllib.parse.urlsplit(path_with_query).path

        # Browser clients send an OPTIONS preflight before any request with an
        # apikey/Authorization header. It selects no database target and writes
        # nothing; answering it locally keeps the literal read/write split intact.
        if method == "OPTIONS":
            self._send_preflight()
            return

        if path == "/__router_health":
            payload = json.dumps(
                {
                    "ok": True,
                    "read_target": "real",
                    "write_target": "test",
                    "safe_methods": sorted(SAFE_METHODS),
                    "unsafe_methods": sorted(UNSAFE_METHODS),
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            for name, value in self._cors_headers().items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(payload)
            return

        if method in SAFE_METHODS:
            target = "real"
            base = CONFIG.read_base
        elif method in UNSAFE_METHODS:
            target = "test"
            base = CONFIG.write_base
        else:
            self.send_error(405, "method_not_routed")
            _log(f"ROUTER method={method} path={path} target=blocked")
            return

        credential = _credential_class(self.headers)
        _log(f"ROUTER method={method} path={path} target={target} credential={credential}")

        length_header = self.headers.get("Content-Length", "0")
        try:
            length = max(int(length_header), 0)
        except ValueError:
            self.send_error(400, "invalid_content_length")
            return
        body = self.rfile.read(length) if length else b""

        url = base + path_with_query
        headers = _rewrite_headers(self.headers, target, credential)
        request = urllib.request.Request(url, data=body or None, method=method, headers=headers)

        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read()
                self._forward(response.status, response.headers, payload, method)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            self._forward(exc.code, exc.headers, payload, method)
        except Exception as exc:  # noqa: BLE001 - fail closed, never fall back to real writes
            _log("ROUTER_UPSTREAM_ERROR=" + type(exc).__name__)
            self.send_error(502, "upstream_unavailable")

    def _forward(self, status: int, headers, payload: bytes, method: str) -> None:
        self.send_response(status)
        for name, value in headers.items():
            lower = name.lower()
            if lower in HOP_BY_HOP or lower in CORS_EXEMPT or lower in {"content-length", "connection"}:
                continue
            self.send_header(name, value)
        for name, value in self._cors_headers().items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(payload)

    def do_OPTIONS(self) -> None:
        self._dispatch()

    def do_GET(self) -> None:
        self._dispatch()

    def do_HEAD(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()

    def do_DELETE(self) -> None:
        self._dispatch()

    def do_OPTIONS(self) -> None:
        self._dispatch()


def main() -> int:
    global CONFIG
    CONFIG = Config()
    server = ThreadingHTTPServer((HOST, PORT), RouterHandler)
    _log(f"ROUTER_READY host={HOST} port={PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
