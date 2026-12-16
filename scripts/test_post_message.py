#!/usr/bin/env python3
"""Test LoveScout POST /api/messages (send chat message)."""
from __future__ import annotations

import json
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
TEST_TEXT = "Hallo! (API test)"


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


def list_matches(auth: str, match_type: int) -> list[dict]:
    params = {
        "MatchType": match_type,
        "IncludeCanSendMessage": "true",
        "MaxResults": 25,
    }
    r = requests.get(f"{HOST}/api/matches", headers=hdrs(auth), params=params, timeout=60)
    print(f"GET /api/matches MatchType={match_type} -> {r.status_code}")
    if r.status_code != 200:
        print(r.text[:500])
        return []
    data = r.json()
    items = data.get("items") or data.get("matches") or []
    if isinstance(items, list):
        return items
    return []


def pick_recipient(items: list[dict]) -> dict | None:
    for it in items:
        if it.get("canSendMessage") is True:
            return it
    return items[0] if items else None


def user_id_from_match(it: dict) -> str | None:
    for k in ("userId", "otherUserId", "recipientUserId", "matchUserId"):
        if it.get(k):
            return str(it[k])
    return None


def send_message(auth: str, recipient: str, body: dict) -> requests.Response:
    return requests.post(
        f"{HOST}/api/messages",
        headers=hdrs(auth),
        json=body,
        timeout=60,
    )


def main() -> int:
    auth = fresh_auth()
    recipient = None
    source = None

    for mt, label in [
        (2, "Matches"),
        (9, "SentReceivedMessages"),
        (4, "ReceivedPendingWithMessages"),
        (0, "ReceivedPending"),
    ]:
        items = list_matches(auth, mt)
        print(f"  items ({label}): {len(items)}")
        cand = pick_recipient(items)
        if cand:
            uid = user_id_from_match(cand)
            if uid:
                recipient = uid
                source = f"{label} canSend={cand.get('canSendMessage')}"
                print(f"  picked {recipient} from {source}")
                break

    if not recipient:
        r = requests.post(
            f"{HOST}/api/v3/search/recommended",
            headers=hdrs(auth),
            json={},
            timeout=60,
        )
        if r.status_code == 200:
            items = r.json().get("items") or []
            if items:
                recipient = items[0]["userId"]
                source = "recommended (fallback; may not allow message)"
                print(f"fallback recipient {recipient}")

    if not recipient:
        print("No recipient found", file=sys.stderr)
        return 2

    iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    attempts = [
        {
            "recipientUserId": recipient,
            "content": TEST_TEXT,
            "deleteReceivedLike": False,
            "useFreeMessage": False,
        },
        {
            "recipientUserId": recipient,
            "content": TEST_TEXT,
            "deleteReceivedLike": False,
            "useFreeMessage": True,
        },
        {
            "recipientUserId": recipient,
            "content": TEST_TEXT,
            "deleteReceivedLike": False,
            "useFreeMessage": True,
            "senderClientEventTime": iso,
        },
    ]

    print(f"\nSending to {recipient} ({source})")
    for i, body in enumerate(attempts, 1):
        print(f"\n--- attempt {i} ---")
        print(json.dumps(body, ensure_ascii=False))
        resp = send_message(auth, recipient, body)
        print("status", resp.status_code)
        try:
            print(json.dumps(resp.json(), indent=2, ensure_ascii=False)[:2500])
        except json.JSONDecodeError:
            print(resp.text[:1500])
        if resp.status_code == 200:
            print("\nMessage send OK")
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())