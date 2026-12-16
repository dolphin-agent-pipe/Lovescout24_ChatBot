import re
import requests
from pathlib import Path

PKG = "de.friendscout24.android.messaging"
ROOT = Path(__file__).resolve().parents[1]
env = {}
for line in ROOT.joinpath(".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"')
base = env["MORELOGIN_API_ADDRESS"].rstrip("/")
tok = requests.post(
    f"{base}/oauth2/token",
    json={
        "client_id": env["MORELOGIN_APP_ID"],
        "client_secret": env["MORELOGIN_API_KEY"],
        "grant_type": "client_credentials",
    },
    timeout=60,
).json()
h = {"Authorization": "Bearer " + tok["data"]["access_token"]}
phone_id = "1742576070042514"
cmd = (
    f"PID=$(pidof {PKG}); echo pid=$PID; "
    f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; sleep 4; "
    f"PID=$(pidof {PKG}); "
    'if [ -z "$PID" ]; then echo no_pid; exit 0; fi; '
    'strings /proc/$PID/mem 2>/dev/null | grep -oE "Bearer eyJ[^ ]+" | head -5'
)
j = requests.post(
    f"{base}/cloudphone/exeCommand",
    headers=h,
    json={"id": phone_id, "command": cmd},
    timeout=300,
).json()
out = j.get("data") or str(j)
print(out[:3000])
found = re.findall(r"Bearer eyJ[A-Za-z0-9._-]+", out)
print("matches", len(found))
if found:
    token = max(found, key=len)
    cache = ROOT / "scripts" / ".lovescout24_auth_token"
    cache.write_text(token, encoding="utf-8")
    print("AUTH_TOKEN=" + token[:80] + "...")
    print("saved", cache)
