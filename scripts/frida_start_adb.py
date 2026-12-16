import json
import time
from pathlib import Path

import requests

PHONE_ID = "1742576070042514"  # lovescout24


def load_env():
    out = {}
    for line in Path(__file__).resolve().parents[1].joinpath(".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def main():
    env = load_env()
    base = env["MORELOGIN_API_ADDRESS"].rstrip("/")
    r = requests.post(
        f"{base}/oauth2/token",
        json={
            "client_id": env["MORELOGIN_APP_ID"],
            "client_secret": env["MORELOGIN_API_KEY"],
            "grant_type": "client_credentials",
        },
        timeout=60,
    ).json()
    h = {"Authorization": "Bearer " + r["data"]["access_token"]}

    def exe(cmd):
        j = requests.post(
            f"{base}/cloudphone/exeCommand",
            headers=h,
            json={"id": PHONE_ID, "command": cmd},
            timeout=120,
        ).json()
        print("---", cmd, "code", j.get("code"))
        print(j.get("data") or "")
        return j

    for c in [
        "cp /sdcard/Download/frida-server /data/local/tmp/frida-server",
        "chmod 755 /data/local/tmp/frida-server",
        "ls -la /data/local/tmp/frida-server",
        "pkill frida-server 2>/dev/null; true",
        "nohup /data/local/tmp/frida-server -D > /data/local/tmp/frida.log 2>&1 </dev/null &",
        "sleep 3; ps -A | grep frida",
        "head -20 /data/local/tmp/frida.log",
        "netstat -an 2>/dev/null | grep 27042",
        "ss -ltn 2>/dev/null | grep 27042",
    ]:
        exe(c)

    upd = requests.post(
        f"{base}/cloudphone/updateAdb", headers=h, json={"id": PHONE_ID}, timeout=60
    ).json()
    print("updateAdb", json.dumps(upd, indent=2))
    time.sleep(3)
    info = requests.post(
        f"{base}/cloudphone/info", headers=h, json={"id": PHONE_ID}, timeout=60
    ).json()
    print("info", json.dumps(info.get("data"), indent=2)[:4000])


if __name__ == "__main__":
    main()