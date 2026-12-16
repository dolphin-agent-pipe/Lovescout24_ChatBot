#!/usr/bin/env python3
"""Fetch LoveScout discover / swipe candidates for liking."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
HOST = "https://g3.match.com"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"


def fresh_auth() -> str:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from auth_util import fresh_auth as _fresh

    return _fresh()




def api_headers(auth: str) -> dict[str, str]:
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def summarize_recommended(data: dict) -> None:
    items = data.get("items") or []
    print(f"recommended totalItems={data.get('totalItems')} count={len(items)}")
    for i, it in enumerate(items[:10]):
        print(
            f"  [{i}] userId={it.get('userId')} distance={it.get('distance')} "
            f"title={it.get('searchTypeTitle')!r} rank={it.get('rank')}"
        )


def summarize_swiper(data: dict) -> None:
    items = data.get("items") or []
    print(f"swiperstack totalItems={data.get('totalItems')} count={len(items)}")
    for i, it in enumerate(items[:10]):
        uid = it.get("userId") or it.get("uid")
        name = it.get("firstName") or it.get("handle") or it.get("userName")
        print(f"  [{i}] userId={uid} name={name!r} keys={list(it.keys())[:8]}")


def main() -> int:
    auth = fresh_auth()
    h = api_headers(auth)

    bodies = [
        ("recommended empty", f"{HOST}/api/v3/search/recommended", {}),
        (
            "recommended DE defaults",
            f"{HOST}/api/v3/search/recommended",
            {"distanceUnit": 1, "filters": [5], "unratedUsersSearchState": {}},
        ),
        (
            "swiper Hanover",
            f"{HOST}/api/affinity/search/swiperstack",
            {
                "latitude": 52.370834,
                "longitude": 9.733559,
                "maxResults": 10,
                "stackSearchType": 3,
            },
        ),
    ]

    for label, url, body in bodies:
        print(f"\n=== {label} ===")
        print("POST", url)
        r = requests.post(url, headers=h, json=body, timeout=60)
        print("status", r.status_code)
        if r.status_code != 200:
            print(r.text[:800])
            continue
        try:
            data = r.json()
        except json.JSONDecodeError:
            print(r.text[:800])
            continue
        if "items" in data and data["items"] and "callId" in (data["items"][0] or {}):
            summarize_recommended(data)
        else:
            summarize_swiper(data)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())