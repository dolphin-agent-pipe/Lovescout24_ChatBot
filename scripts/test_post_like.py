#!/usr/bin/env python3
"""Fetch one recommended user and POST a like (UserlikesApi)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
# LikesOriginType.OnePushMobile (discover default)
FEATURE_ORIGIN_ONE_PUSH_MOBILE = 15


def fresh_auth() -> str:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from auth_util import fresh_auth as _fresh

    return _fresh()




def headers(auth: str) -> dict[str, str]:
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def pick_candidate(auth: str) -> dict:
    r = requests.post(
        f"{HOST}/api/v3/search/recommended",
        headers=headers(auth),
        json={},
        timeout=60,
    )
    r.raise_for_status()
    items = r.json().get("items") or []
    if not items:
        raise RuntimeError("no recommended users")
    return items[0]


def post_like(auth: str, body: dict) -> requests.Response:
    return requests.post(
        f"{HOST}/api/userlikes",
        headers=headers(auth),
        json=body,
        timeout=60,
    )


def main() -> int:
    auth = fresh_auth()
    cand = pick_candidate(auth)
    user_id = cand["userId"]
    tracking = cand.get("trackingId") or cand.get("callId")
    print("candidate userId:", user_id)
    print("trackingId:", tracking)
    print("callId:", cand.get("callId"))

    attempts = [
        {"recipientUserId": user_id},
        {
            "recipientUserId": user_id,
            "featureOrigin": FEATURE_ORIGIN_ONE_PUSH_MOBILE,
        },
        {
            "recipientUserId": user_id,
            "featureOrigin": FEATURE_ORIGIN_ONE_PUSH_MOBILE,
            "trackingId": tracking,
        },
    ]

    for i, body in enumerate(attempts):
        if body.get("trackingId") is None and i == 2:
            continue
        print(f"\n--- attempt {i + 1} ---")
        print(json.dumps(body))
        resp = post_like(auth, body)
        print("status", resp.status_code)
        text = resp.text
        try:
            data = resp.json()
            print(json.dumps(data, indent=2)[:2000])
        except json.JSONDecodeError:
            print(text[:1000])
        if resp.status_code == 200:
            print("\nLike succeeded for", user_id)
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())