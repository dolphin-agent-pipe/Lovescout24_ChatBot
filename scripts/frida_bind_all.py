import json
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
        print("---", cmd)
        print(j.get("data") or j)

    exe("pkill frida-server 2>/dev/null; true")
    exe(
        "nohup /data/local/tmp/frida-server -l 0.0.0.0:27042 -D > /data/local/tmp/frida.log 2>&1 </dev/null &"
    )
    exe("sleep 2; ss -ltn | grep 27042")
    for body in [
        {"id": PHONE_ID},
        {"ids": [PHONE_ID]},
        {"ids": [PHONE_ID], "id": PHONE_ID},
    ]:
        j = requests.post(
            f"{base}/cloudphone/updateAdb", headers=h, json=body, timeout=60
        ).json()
        print("updateAdb", body, json.dumps(j))


if __name__ == "__main__":
    main()