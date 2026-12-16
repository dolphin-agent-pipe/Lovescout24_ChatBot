"""Open-API-only token probe on cloud phone (no ADB/SSH)."""
import re
import requests
from pathlib import Path

PKG = "de.friendscout24.android.messaging"
ROOT = Path(__file__).resolve().parents[1]
PHONE_ID = "1742576070042514"
CACHE = ROOT / "scripts" / ".lovescout24_auth_token"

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


def exe(cmd: str) -> str:
    j = requests.post(
        f"{base}/cloudphone/exeCommand",
        headers=h,
        json={"id": PHONE_ID, "command": cmd},
        timeout=300,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(j)
    return j.get("data") or ""


def find_jwts(text: str) -> list[str]:
    return re.findall(r"Bearer eyJ[A-Za-z0-9._-]+", text) + re.findall(r"eyJ[A-Za-z0-9._-]{20,}\.[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+", text)


cmds = [
    f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; sleep 5",
    f"grep -rahoE 'Bearer eyJ[^\"\\x27 ]+' /data/data/{PKG} 2>/dev/null | head -5",
    f"grep -rahoE 'eyJ[A-Za-z0-9._-]{10,}\\.[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+' /data/data/{PKG}/cache /data/data/{PKG}/files 2>/dev/null | head -10",
    "logcat -d -t 400 | grep -oE 'Bearer eyJ[^ ]+' | head -5",
]
all_out = ""
for c in cmds:
    try:
        out = exe(c)
        all_out += out + "\n"
        print("---", c[:70])
        print(out[:800])
    except Exception as e:
        print("fail", c[:40], e)

tokens = find_jwts(all_out)
print("jwt candidates", len(tokens))
best = None
for t in tokens:
    t = t if t.startswith("Bearer ") else f"Bearer {t}"
    if len(t) > 100:
        best = max([best, t], key=lambda x: len(x) if x else 0)
if best:
    CACHE.write_text(best, encoding="utf-8")
    print("saved", CACHE, "len", len(best))
else:
    print("no token found")
