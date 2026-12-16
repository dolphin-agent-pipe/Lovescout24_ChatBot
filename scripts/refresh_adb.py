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

    for body in [
        {"ids": [PHONE_ID], "enableAdb": True},
        {"ids": [PHONE_ID], "enableAdb": 1},
        {"ids": [PHONE_ID], "enableAdb": True, "id": PHONE_ID},
    ]:
        j = requests.post(
            f"{base}/cloudphone/updateAdb", headers=h, json=body, timeout=60
        ).json()
        print("updateAdb", body, json.dumps(j))

    time.sleep(3)
    page = requests.post(
        f"{base}/cloudphone/page",
        headers=h,
        json={"pageNo": 1, "pageSize": 50},
        timeout=60,
    ).json()
    for row in (page.get("data") or {}).get("dataList") or []:
        if str(row.get("id")) == PHONE_ID:
            adb = row.get("adbInfo") or {}
            print("fresh adbInfo (redacted pwd len):", {k: (len(adb[k]) if k == "adbPassword" else adb[k]) for k in adb})
            # print full for local script use - user asked for token extraction
            print("FULL", json.dumps(adb))


if __name__ == "__main__":
    main()