#!/usr/bin/env python3
"""List MoreLogin cloud phones (envName, id, status)."""
from __future__ import annotations

import json
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
PHONE_ID_CHRISTY = "1741989852198856"


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def api_headers() -> tuple[str, dict]:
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
    return base, {"Authorization": "Bearer " + r["data"]["access_token"]}


def main() -> int:
    base, h = api_headers()
    page_no = 1
    matches: list[dict] = []
    while page_no <= 20:
        page = requests.post(
            f"{base}/cloudphone/page",
            headers=h,
            json={"pageNo": page_no, "pageSize": 50},
            timeout=60,
        ).json()
        data = page.get("data") or {}
        items = data.get("dataList") or []
        if not items:
            break
        for row in items:
            name = (row.get("envName") or "").lower()
            remark = (row.get("envRemark") or "").lower()
            if "christy" in name or row.get("id") == PHONE_ID_CHRISTY:
                continue
            if "lovescout" in name or "love scout" in name or "lovescout" in remark:
                matches.append(row)
        pages = int(data.get("pages") or 1)
        if page_no >= pages:
            break
        page_no += 1

    print(json.dumps([{
        "id": r.get("id"),
        "envName": r.get("envName"),
        "envRemark": r.get("envRemark"),
        "envStatus": r.get("envStatus"),
        "groupName": r.get("groupName"),
    } for r in matches], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())