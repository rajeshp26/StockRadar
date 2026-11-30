#!/usr/bin/env python3
"""Inspect minified Next build output for rate-limit tier constants.

Test-only diagnostic. Prints file names and short snippets only. No secrets.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "web" / ".next-e2e-3100"
PATTERN = re.compile(r"maxRequests")

for path in sorted(DIST.rglob("*.js")):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        continue
    for match in PATTERN.finditer(text):
        start = max(0, match.start() - 140)
        end = min(len(text), match.end() + 140)
        print(f"{path.relative_to(ROOT)}: ...{text[start:end]}...")
