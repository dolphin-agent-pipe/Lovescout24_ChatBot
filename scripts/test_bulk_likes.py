#!/usr/bin/env python3
"""Like many discover/recommended users via LoveScout API."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://g3.match.com"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
FEATURE_ORIGIN_ONE_PUSH_MOBILE = 15
LOVESCOUT24_PROFILE = "lovescout24"
REFRESH_TTL = "2700"


def fresh_auth(profile: str = LOVESCOUT24_PROFILE) -> str:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from auth_util import fresh_auth as _fresh

    return _fresh(profile)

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


def refresh_auth(auth: str) -> str:
    r = requests.post(
        f"{HOST}/api/auth/refresh",
        headers={
            **hdrs(auth),
            "X-InternalSettings": REFRESH_TTL,
        },
        json={},
        timeout=60,
    )
    if r.status_code != 200:
        raise RuntimeError(f"refresh {r.status_code}: {r.text[:300]}")
    token = r.json().get("token") or ""
    if not token:
        raise RuntimeError("refresh missing token")
    return token if token.startswith("Bearer ") else f"Bearer {token}"


def search_bucket(item: dict) -> str:
    st = item.get("searchType")
    if isinstance(st, str) and st:
        return st
    title = item.get("searchTypeTitle")
    if isinstance(title, str) and title:
        return title.replace(" ", "")
    return "RecommendedYml"


def fetch_recommended(
    auth: str,
    search_state: dict[str, list[str]],
    proxies: dict[str, str] | None = None,
) -> list[dict]:
    # Ask for the next page first. An empty body returns the same unrated
    # stack, which is why blacklist skips never moved on to new people.
    bodies: list[dict] = []
    if search_state:
        bodies.append({"distanceUnit": 1, "filters": [5], "unratedUsersSearchState": search_state})
        bodies.append({"unratedUsersSearchState": search_state})
    bodies.append({})
    if not search_state:
        bodies.append({"distanceUnit": 1, "filters": [5]})
    for body in bodies:
        body = {k: v for k, v in body.items() if v}
        r = requests.post(
            f"{HOST}/api/v3/search/recommended",
            headers=hdrs(auth),
            json=body,
            timeout=60,
            proxies=proxies,
        )
        if r.status_code != 200:
            continue
        items = r.json().get("items") or []
        if items:
            return items
    return []


def fetch_swiper(auth: str, proxies: dict[str, str] | None = None) -> list[dict]:
    r = requests.post(
        f"{HOST}/api/affinity/search/swiperstack",
        headers=hdrs(auth),
        json={
            "latitude": 52.370834,
            "longitude": 9.733559,
            "maxResults": 50,
            "stackSearchType": 3,
        },
        timeout=60,
        proxies=proxies,
    )
    if r.status_code != 200:
        return []
    return r.json().get("items") or []


def dislike_user(
    auth: str,
    user_id: str,
    tracking: str | None,
    proxies: dict[str, str] | None = None,
) -> tuple[int, dict | None]:
    """POST /api/userdislikes. Same body fields as a like."""
    body: dict = {
        "recipientUserId": user_id,
        "featureOrigin": FEATURE_ORIGIN_ONE_PUSH_MOBILE,
    }
    if tracking:
        body["trackingId"] = tracking
    r = requests.post(
        f"{HOST}/api/userdislikes",
        headers=hdrs(auth),
        json=body,
        timeout=60,
        proxies=proxies,
    )
    data = None
    try:
        data = r.json()
    except json.JSONDecodeError:
        pass
    return r.status_code, data


def like_user(
    auth: str,
    user_id: str,
    tracking: str | None,
    proxies: dict[str, str] | None = None,
) -> tuple[int, dict | None]:
    body: dict = {
        "recipientUserId": user_id,
        "featureOrigin": FEATURE_ORIGIN_ONE_PUSH_MOBILE,
    }
    if tracking:
        body["trackingId"] = tracking
    r = requests.post(
        f"{HOST}/api/userlikes",
        headers=hdrs(auth),
        json=body,
        timeout=60,
        proxies=proxies,
    )
    data = None
    try:
        data = r.json()
    except json.JSONDecodeError:
        pass
    return r.status_code, data


def main() -> int:
    parser = argparse.ArgumentParser(description="Bulk like LoveScout users")
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--profile", default=LOVESCOUT24_PROFILE)
    parser.add_argument("--delay", type=float, default=0.35)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    auth = fresh_auth(args.profile)
    liked: set[str] = set()
    search_state: dict[str, list[str]] = defaultdict(list)
    ok = fail = skip = mutual = 0
    likes_remaining: int | None = None
    empty_rounds = 0
    last_refresh = time.time()

    print(f"Target likes: {args.count} | profile {args.profile}")

    while ok < args.count:
        if time.time() - last_refresh > 40 * 60:
            try:
                auth = refresh_auth(auth)
                last_refresh = time.time()
                print("refreshed auth token")
            except RuntimeError as exc:
                print("refresh failed:", exc, file=sys.stderr)

        queue = fetch_recommended(auth, dict(search_state))
        source = "recommended"
        if not queue:
            queue = fetch_swiper(auth)
            source = "swiper"
        if not queue:
            empty_rounds += 1
            if empty_rounds >= 5:
                print("no more candidates after 5 empty rounds", file=sys.stderr)
                break
            time.sleep(2.0)
            continue
        empty_rounds = 0

        progress = False
        for cand in queue:
            if ok >= args.count:
                break
            uid = cand.get("userId") or cand.get("uid")
            if not uid or uid in liked:
                skip += 1
                continue
            tracking = cand.get("trackingId") or cand.get("callId")
            if args.dry_run:
                print(f"[dry-run] would like {uid} from {source}")
                liked.add(uid)
                ok += 1
                progress = True
                continue

            status, data = like_user(auth, uid, tracking)
            if status == 401:
                try:
                    auth = fresh_auth(args.profile)
                    last_refresh = time.time()
                    status, data = like_user(auth, uid, tracking)
                except RuntimeError:
                    print("auth dead", file=sys.stderr)
                    break
            if status == 200 and data:
                ok += 1
                liked.add(uid)
                bucket = search_bucket(cand)
                search_state[bucket].append(uid)
                if data.get("causedMutualMatch"):
                    mutual += 1
                lr = data.get("likesRemaining")
                if lr is not None:
                    likes_remaining = lr
                progress = True
                if ok % 10 == 0 or ok <= 3:
                    print(
                        f"  [{ok}/{args.count}] {uid} mutual={data.get('causedMutualMatch')} "
                        f"likesRemaining={likes_remaining} source={source}"
                    )
                if likes_remaining is not None and likes_remaining <= 0:
                    print("likesRemaining=0, stopping")
                    break
            else:
                fail += 1
                if fail <= 5 or fail % 20 == 0:
                    snippet = json.dumps(data)[:200] if data else ""
                    print(f"  fail {uid} status={status} body={snippet}")

            time.sleep(args.delay)

        if likes_remaining is not None and likes_remaining <= 0:
            break
        if not progress:
            empty_rounds += 1
            if empty_rounds >= 5:
                break
            time.sleep(1.5)

    print(
        f"\nDone: success={ok} failed={fail} skipped_dup={skip} mutual={mutual} "
        f"likesRemaining={likes_remaining}"
    )
    return 0 if ok > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())