#!/usr/bin/env python3
"""Test-only same-origin gateway for the isolated Supabase project.

The production CSP is deliberately unchanged: it allows browser connections to
'self' (localhost:3100) but not the isolated Supabase port. The E2E harness
serves the built Next artifact on an internal port and exposes it publicly on
localhost:3100 through this gateway. Requests under Supabase API prefixes are
forwarded to the isolated test Supabase project; everything else is forwarded
to the internal Next server.

The browser therefore talks only to its own origin, so no test-only app change
is required. No credentials or tokens are logged.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "::"  # dual-stack: Node/Playwright may resolve localhost to ::1 or 127.0.0.1
PORT = 3100
SUPABASE_PREFIXES = ("/auth/v1/", "/rest/v1/", "/realtime/v1/", "/storage/v1/")
HOP_BY_HOP = frozenset(
    {
        "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
        "te", "trailers", "transfer-encoding", "upgrade", "content-length",
    }
)
LOG_PATH = os.environ.get("E2E_CSP_GATEWAY_LOG", "")


def _upstream() -> tuple[str, str]:
    supabase = os.environ.get("E2E_BROWSER_SUPABASE_UPSTREAM", "http://127.0.0.1:55421").rstrip("/")
    frontend = os.environ.get("E2E_FRONTEND_UPSTREAM", "http://127.0.0.1:3101").rstrip("/")
    return supabase, frontend


def _log(method: str, path: str, target: str, status: int) -> None:
    if not LOG_PATH:
        return
    line = json.dumps(
        {
            "ts": time.time(),
            "method": method,
            "path": path,
            "target": target,
            "status": status,
        },
        separators=(",", ":"),
    )
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StockerProE2ECspGateway/1"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _target(self, path: str) -> tuple[str, str]:
        supabase, frontend = _upstream()
        if path.startswith(SUPABASE_PREFIXES):
            return supabase, "supabase_test"
        return frontend, "frontend"

    def _headers(self, target_host: str, preserve_host: bool) -> dict[str, str]:
        headers: dict[str, str] = {}
        for name, value in self.headers.items():
            lower = name.lower()
            if lower in HOP_BY_HOP:
                continue
            headers[name] = value
        # Next renders absolute URLs from Host; preserve the public host for it.
        # Supabase expects the upstream host for virtual-host routing.
        if not preserve_host:
            headers["Host"] = target_host
        return headers

    def _forward(self) -> None:
        method = self.command.upper()
        target, target_name = self._target(self.path)
        target_host = urllib.request.urlsplit(target).netloc
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        request = urllib.request.Request(
            target + self.path,
            data=body,
            method=method,
            headers=self._headers(target_host, target_name == "frontend"),
        )
        status = 502
        payload = b"bad gateway"
        response_headers: list[tuple[str, str]] = []
        upstream = None
        streaming = False
        try:
            upstream = urllib.request.urlopen(request, timeout=60)
            status = upstream.getcode()
            response_headers = list(upstream.headers.items())
            content_type = upstream.headers.get("Content-Type", "")
            streaming = "text/event-stream" in content_type.lower()
            if not streaming:
                payload = upstream.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            payload = exc.read()
            response_headers = list(exc.headers.items())
        except (urllib.error.URLError, OSError) as exc:
            status = 502
            payload = ("upstream_unavailable:" + type(exc).__name__).encode("utf-8")

        self.send_response(status)
        for name, value in response_headers:
            lower = name.lower()
            if lower in HOP_BY_HOP or lower in (
                "access-control-allow-origin", "content-length", "transfer-encoding"
            ):
                continue
            self.send_header(name, value)
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
        if streaming:
            # A buffering proxy makes a correct SSE backend look silent: the
            # browser cannot see frames until the stream closes. Relay chunks
            # incrementally so production streaming code is exercised as-is.
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            _log(method, urllib.request.urlsplit(self.path).path, target_name, status)
            if method != "HEAD":
                while upstream is not None:
                    chunk = (
                        upstream.read1(4096)
                        if hasattr(upstream, "read1")
                        else upstream.read(1)
                    )
                    if not chunk:
                        break
                    self.wfile.write(f"{len(chunk):X}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
        else:
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if method != "HEAD" and payload:
                self.wfile.write(payload)
            _log(method, urllib.request.urlsplit(self.path).path, target_name, status)
        if upstream is not None:
            upstream.close()

    def do_OPTIONS(self) -> None:
        self._forward()

    def do_GET(self) -> None:
        self._forward()

    def do_HEAD(self) -> None:
        self._forward()

    def do_POST(self) -> None:
        self._forward()

    def do_PUT(self) -> None:
        self._forward()

    def do_PATCH(self) -> None:
        self._forward()

    def do_DELETE(self) -> None:
        self._forward()


class DualStackServer(ThreadingHTTPServer):
    address_family = socket.AF_INET6

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()


def main() -> int:
    _, frontend = _upstream()
    if not frontend:
        print("GATEWAY_FAIL=frontend_upstream_missing")
        return 3
    server = DualStackServer((HOST, PORT), GatewayHandler)
    print(f"GATEWAY_READY=dual-stack:{PORT}")
    sys.stdout.flush()
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
