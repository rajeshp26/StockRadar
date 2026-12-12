"""X-21: a quarantine list that grows silently turns a red gate green.

The historical 92-entry burn-down is complete; this test is the durable guard
that keeps `known_failures.txt` from reintroducing deselection without a
deliberate review.
"""

from pathlib import Path

QUARANTINE = Path(__file__).resolve().parent / "known_failures.txt"


def test_known_failures_has_no_active_node_ids():
    lines = QUARANTINE.read_text(encoding="utf-8").splitlines()
    active = [
        line.strip()
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert active == [], f"quarantine list is not empty: {active}"
