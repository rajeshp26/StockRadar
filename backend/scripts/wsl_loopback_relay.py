#!/usr/bin/env python3
"""Windows-side TCP relay: 127.0.0.1:<port> -> the WSL backend on the same port.

Why this exists
---------------
The Next proxy in dev-setupfinal.ps1 is pinned to `http://127.0.0.1:8001` so it
does not depend on the dynamic WSL IP. That relies on WSL2 localhostForwarding
publishing the WSL listener on Windows loopback. On this host that forwarding
does not create a listener: Windows gets ECONNREFUSED while the WSL IP itself is
healthy. This relay owns the Windows loopback port and forwards to the WSL IP,
re-resolving the IP periodically so WSL restarts do not strand it.

It is intentionally a plain TCP relay (no HTTP parsing): it must be transparent
to SSE streams, chunked responses and auth headers.
"""
from __future__ import annotations

import argparse
import socket
import subprocess
import threading
import time

IP_TTL_SECONDS = 30.0


def resolve_wsl_ip() -> str:
    proc = subprocess.run(
        ["wsl.exe", "-e", "hostname", "-I"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    parts = proc.stdout.split()
    if not parts:
        raise RuntimeError(
            "could not resolve WSL IP: " + (proc.stderr or "wsl.exe returned no address").strip()[:200]
        )
    return parts[0]


class Relay:
    def __init__(self, listen_host: str, listen_port: int, target_port: int) -> None:
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.target_port = target_port
        self._ip = ""
        self._ip_at = 0.0
        self._lock = threading.Lock()

    def target(self, force: bool = False) -> tuple[str, int]:
        with self._lock:
            now = time.monotonic()
            if force or not self._ip or now - self._ip_at > IP_TTL_SECONDS:
                self._ip = resolve_wsl_ip()
                self._ip_at = now
            return self._ip, self.target_port

    @staticmethod
    def _drain(source: socket.socket, sink: socket.socket) -> None:
        try:
            while True:
                chunk = source.recv(65536)
                if not chunk:
                    break
                sink.sendall(chunk)
        except OSError:
            pass
        finally:
            for sock in (source, sink):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass

    def _handle(self, client: socket.socket) -> None:
        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        upstream: socket.socket | None = None
        try:
            host, port = self.target()
            try:
                upstream = socket.create_connection((host, port), timeout=5)
            except OSError:
                host, port = self.target(force=True)
                upstream = socket.create_connection((host, port), timeout=5)
            # Bound connection setup, not the lifetime of the relayed stream.
            # SSE keep-alives can arrive at the five-second boundary.
            upstream.settimeout(None)
            upstream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            try:
                client.close()
            except OSError:
                pass
            return

        worker = threading.Thread(
            target=self._drain, args=(client, upstream), daemon=True
        )
        worker.start()
        self._drain(upstream, client)
        worker.join(timeout=2)

    def serve(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.listen_host, self.listen_port))
        server.listen(256)
        while True:
            client, _ = server.accept()
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen-host", default="127.0.0.1")
    parser.add_argument("--listen-port", type=int, default=8001)
    parser.add_argument("--target-port", type=int, default=8001)
    args = parser.parse_args()
    Relay(args.listen_host, args.listen_port, args.target_port).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
