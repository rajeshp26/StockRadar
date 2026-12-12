import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import dotenv
import jwt

env = dotenv.dotenv_values(Path(__file__).resolve().parent.parent / ".env")
JWT_SECRET = env["SUPABASE_JWT_SECRET"]
payload = {
    "sub": os.environ.get("E2E_USER_ID", "00000000-0000-0000-0000-000000000000"),
    "aud": "authenticated", "role": "authenticated",
    "iat": int(datetime.now().timestamp()),
    "exp": int((datetime.now() + timedelta(hours=1)).timestamp()),
    "email": os.environ.get("E2E_USER_EMAIL", "user@example.com"),
}
token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")

r = subprocess.run(
    ["curl.exe", "-s", "-H", f"Authorization: Bearer {token}", "http://localhost:8001/companies/search?symbol=AAPL"],
    capture_output=True, text=True, timeout=15
)
d = json.loads(r.stdout)
print(json.dumps(d, indent=2, default=str)[:500])
