import json
import time
from pathlib import Path

import requests

pid = "1742576070042514"
env = {}
for line in Path(__file__).resolve().parents[1].joinpath(".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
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
requests.post(
    f"{base}/cloudphone/updateAdb",
    headers=h,
    json={"ids": [pid], "enableAdb": True},
    timeout=60,
)
time.sleep(2)
page = requests.post(
    f"{base}/cloudphone/page",
    headers=h,
    json={"pageNo": 1, "pageSize": 50},
    timeout=60,
).json()
for row in (page.get("data") or {}).get("dataList") or []:
    if str(row.get("id")) == pid:
        print(json.dumps(row.get("adbInfo") or {}, indent=2))