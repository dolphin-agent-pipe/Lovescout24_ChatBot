#!/usr/bin/env python3
"""Like a recommended user, then POST /api/messages to the same user."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
FEATURE_ORIGIN_ONE_PUSH_MOBILE = 15
FEATURE_ORIGIN_NEW_DISCOVER_RECOMMENDED = 82
MSG_TEXT = "Hallo! (API test nach Like)"


def fresh_auth() -> str:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from auth_util import fresh_auth as _fresh

    return _fresh()




def hdrs(auth: str) -> dict[str, str]:
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def presentation_pending(auth: str, user_id: str) -> None:
    r = requests.get(
        f"{HOST}/api/presentation/matches",
        headers=hdrs(auth),
        params={
            "matchType": 4,
            "IncludePendingMatches": "true",
            "IncludeExpertConversations": "false",
            "PageIndex": 0,
            "PageSize": 50,
            "IncludeSelfieVerificationStatus": "true",
        },
        timeout=60,
    )
    print(f"GET presentation/matches matchType=4 -> {r.status_code}")
    if r.status_code != 200:
        print(r.text[:400])
        return
    data = r.json()
    items = (data.get("matches") or {}).get("items") or []
    hit = [it for it in items if it.get("userId") == user_id]
    print(f"  pending-with-messages items={len(items)}, target listed={bool(hit)}")
    if hit:
        print("  match item:", json.dumps(hit[0], ensure_ascii=False)[:600])


def main() -> int:
    auth = fresh_auth()
    rec = requests.post(
        f"{HOST}/api/v3/search/recommended",
        headers=hdrs(auth),
        json={},
        timeout=60,
    )
    rec.raise_for_status()
    items = rec.json().get("items") or []
    if not items:
        print("no recommended users", file=sys.stderr)
        return 2

    cand = items[min(3, len(items) - 1)]
    user_id = cand["userId"]
    tracking = cand.get("trackingId")
    print("candidate userId:", user_id)
    print("trackingId:", tracking)

    like_body = {
        "recipientUserId": user_id,
        "featureOrigin": FEATURE_ORIGIN_ONE_PUSH_MOBILE,
    }
    if tracking:
        like_body["trackingId"] = tracking
    print("\n--- POST /api/userlikes ---")
    print(json.dumps(like_body, ensure_ascii=False))
    like_resp = requests.post(
        f"{HOST}/api/userlikes",
        headers=hdrs(auth),
        json=like_body,
        timeout=60,
    )
    print("like status", like_resp.status_code)
    try:
        like_data = like_resp.json()
        print(json.dumps(like_data, indent=2, ensure_ascii=False)[:1500])
    except json.JSONDecodeError:
        print(like_resp.text[:800])
        return 1

    if like_resp.status_code != 200:
        return 1

    mutual = like_data.get("causedMutualMatch")
    print("causedMutualMatch:", mutual)
    presentation_pending(auth, user_id)

    iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    msg_attempts = [
        {
            "recipientUserId": user_id,
            "content": MSG_TEXT,
            "featureOrigin": FEATURE_ORIGIN_NEW_DISCOVER_RECOMMENDED,
            "trackingId": tracking,
            "deleteReceivedLike": False,
            "useFreeMessage": False,
        },
        {
            "recipientUserId": user_id,
            "content": MSG_TEXT,
            "featureOrigin": FEATURE_ORIGIN_NEW_DISCOVER_RECOMMENDED,
            "trackingId": tracking,
            "deleteReceivedLike": False,
            "useFreeMessage": True,
            "senderClientEventTime": iso,
        },
    ]

    msg_ok = False
    for i, body in enumerate(msg_attempts, 1):
        if body.get("trackingId") is None and i == 1:
            body = {k: v for k, v in body.items() if k != "trackingId"}
        print(f"\n--- POST /api/messages attempt {i} ---")
        print(json.dumps({k: v for k, v in body.items() if v is not None}, ensure_ascii=False))
        msg_resp = requests.post(
            f"{HOST}/api/messages",
            headers=hdrs(auth),
            json=body,
            timeout=60,
        )
        print("message status", msg_resp.status_code)
        try:
            msg_data = msg_resp.json()
            print(json.dumps(msg_data, indent=2, ensure_ascii=False)[:2000])
        except json.JSONDecodeError:
            print(msg_resp.text[:800])
            continue
        if msg_resp.status_code == 200:
            msg_ok = True
            break

    gm = requests.get(
        f"{HOST}/api/messages",
        headers=hdrs(auth),
        params={"UserId": user_id, "MaxResults": 10},
        timeout=60,
    )
    print(f"\nGET /api/messages UserId={user_id} -> {gm.status_code}")
    print(gm.text[:800])

    return 0 if msg_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())