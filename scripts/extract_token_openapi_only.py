"""Open API token extraction attempts (no SSH/ADB)."""
import re
import time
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


def pick_token(text: str) -> str | None:
    bears = re.findall(r"Bearer eyJ[A-Za-z0-9._-]+", text)
    if bears:
        return max(bears, key=len)
    jwts = re.findall(r"eyJ[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+", text)
    if jwts:
        return "Bearer " + max(jwts, key=len)
    return None

# ensure app up + frida
exe(
    f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1; "
    "cp /sdcard/Download/frida-server /data/local/tmp/frida-server 2>/dev/null; "
    "chmod 755 /data/local/tmp/frida-server; pkill frida-server 2>/dev/null; "
    "nohup /data/local/tmp/frida-server -l 0.0.0.0:27042 -D >/data/local/tmp/frida.log 2>&1 &"
)
time.sleep(2)

cmds = [
    f"PID=$(pidof {PKG}); echo pid=$PID; "
    f"if [ -n \"$PID\" ]; then strings /proc/$PID/mem 2>/dev/null | grep -oE 'Bearer eyJ[^ ]+' | head -3; fi",
    f"grep -rahoE 'eyJ[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+' /data/data/{PKG} 2>/dev/null | head -20",
    f"find /data/data/{PKG} -name '*.db' 2>/dev/null | head -5 | while read f; do echo DB:$f; strings \"$f\" | grep -oE 'Bearer eyJ[^ ]+' | head -2; strings \"$f\" | grep -oE 'eyJ[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+\\.[A-Za-z0-9._-]+' | head -2; done",
    "logcat -c; sleep 1; logcat -d | grep -iE 'authorization|bearer|eyJ' | tail -20",
]
blob = ""
for c in cmds:
    try:
        out = exe(c)
        blob += out + "\n"
        print("---")
        print(out[:1000])
    except Exception as exc:
        print("err", exc)

token = pick_token(blob)
if token:
    CACHE.write_text(token, encoding="utf-8")
    print("SAVED", len(token))
else:
    print("NO_TOKEN")
