import json
from pathlib import Path

import requests

PHONE_ID = "1742576070042514"  # lovescout24 (was Christy)


def main():
    env = {}
    for line in Path(__file__).resolve().parents[1].joinpath(".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"')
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
    for c in ["id", "pgrep -a frida-server", "pidof de.friendscout24.android.messaging"]:
        j = requests.post(
            f"{base}/cloudphone/exeCommand",
            headers=h,
            json={"id": PHONE_ID, "command": c},
            timeout=60,
        ).json()
        print(c, "=>", (j.get("data") or "").strip()[:200])
    page = requests.post(
        f"{base}/cloudphone/page",
        headers=h,
        json={"pageNo": 1, "pageSize": 50},
        timeout=60,
    ).json()
    for row in (page.get("data") or {}).get("dataList") or []:
        if str(row.get("id")) == PHONE_ID:
            print("envStatus", row.get("envStatus"))
            print("adbInfo", json.dumps(row.get("adbInfo")))


if __name__ == "__main__":
    main()