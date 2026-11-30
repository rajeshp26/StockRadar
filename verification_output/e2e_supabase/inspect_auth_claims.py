"""Print only time claims from saved E2E auth JWTs; never print token material."""
from __future__ import annotations

import base64
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$")
JWT_FIELDS = {"access_token", "id_token", "refresh_token", "provider_token"}
TIME_CLAIMS = ("iat", "nbf", "exp")


def decode_payload(token: str) -> dict:
    part = token.split(".")[1]
    part += "=" * (-len(part) % 4)
    return json.loads(base64.urlsafe_b64decode(part.encode("ascii")))


def walk(value: object):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in JWT_FIELDS and isinstance(item, str) and TOKEN_RE.match(item):
                yield key, item
            else:
                yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)


def print_shape(value: object, prefix: str = "$", depth: int = 0) -> None:
    if depth > 6:
        print(f"{prefix}: <depth-limit>")
        return
    if isinstance(value, dict):
        print(f"{prefix}: object keys={sorted(value.keys())}")
        for key, item in value.items():
            print_shape(item, f"{prefix}.{key}", depth + 1)
    elif isinstance(value, list):
        print(f"{prefix}: array len={len(value)}")
        for index, item in enumerate(value[:2]):
            print_shape(item, f"{prefix}[{index}]", depth + 1)
    elif isinstance(value, str):
        print(f"{prefix}: string len={len(value)} token_like={bool(TOKEN_RE.match(value))}")
    else:
        print(f"{prefix}: {type(value).__name__}")


def main() -> None:
    args = sys.argv[1:]
    shape_only = "--shape" in args
    args = [arg for arg in args if arg != "--shape"]
    path = Path(args[0] if args else "web/e2e/.auth/user.json")
    state = json.loads(path.read_text(encoding="utf-8"))
    if shape_only:
        print_shape(state)
        return
    now = int(time.time())
    print(f"NOW_EPOCH={now}")
    found = 0
    for cookie in state.get("cookies", []):
        value = cookie.get("value")
        if isinstance(value, str) and TOKEN_RE.match(value):
            claims = decode_payload(value)
            times = {name: claims.get(name) for name in TIME_CLAIMS if name in claims}
            issuer = claims.get("iss")
            issuer_host = urlsplit(issuer).netloc if isinstance(issuer, str) else None
            label = f"cookie:{cookie.get('name')}"
            print(f"FIELD={label} TIME_CLAIMS={json.dumps(times, sort_keys=True)} ISSUER_HOST={issuer_host}")
            for name, epoch in times.items():
                if isinstance(epoch, (int, float)):
                    print(f"DELTA_{name.upper()}_SECONDS={int(epoch) - now}")
            found += 1
    for field, token in walk(state):
        claims = decode_payload(token)
        times = {name: claims.get(name) for name in TIME_CLAIMS if name in claims}
        issuer = claims.get("iss")
        issuer_host = urlsplit(issuer).netloc if isinstance(issuer, str) else None
        print(f"FIELD={field} TIME_CLAIMS={json.dumps(times, sort_keys=True)} ISSUER_HOST={issuer_host}")
        for name, epoch in times.items():
            if isinstance(epoch, (int, float)):
                print(f"DELTA_{name.upper()}_SECONDS={int(epoch) - now}")
        found += 1
    print(f"JWT_COUNT={found}")


if __name__ == "__main__":
    main()
