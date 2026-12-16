"""LoveScout HTTP helpers shared by likes and chat."""
from __future__ import annotations

import base64
import json
import time

import requests

HOST = "https://g3.match.com"
UA = "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)"
UMID = "99883038-683c-4f44-bb1a-a7fdbb20b068"


class SessionExpired(RuntimeError):
    """LoveScout rejected the saved token."""


def headers(token: str) -> dict[str, str]:
    auth = token.strip()
    if not auth.startswith("Bearer "):
        auth = f"Bearer {auth}"
    return {
        "Authorization": auth,
        "sitecode": "41",
        "User-Agent": UA,
        "UMID": UMID,
        "Accept-Language": "de-DE",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def claims(token: str) -> dict:
    try:
        payload = token.strip().split()[-1].split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def token_expiry(token: str) -> int | None:
    exp = claims(token).get("exp")
    if isinstance(exp, (int, float)):
        return int(exp)
    return None


def token_subject(token: str) -> str:
    sub = claims(token).get("sub")
    return str(sub) if sub else ""


def expiry_iso(token: str) -> str | None:
    exp = token_expiry(token)
    if not exp:
        return None
    from datetime import datetime, timezone

    return datetime.fromtimestamp(exp, timezone.utc).replace(microsecond=0).isoformat()


def read_saved_token(profile_name: str) -> str:
    from extract_auth_token import token_cache_path

    import lovescout.paths  # noqa: F401

    if not profile_name:
        return ""
    path = token_cache_path(profile_name)
    if not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return ""
    return raw if raw.startswith("Bearer ") else f"Bearer {raw}"


def saved_token_expired_at(profile_name: str) -> str | None:
    """UTC expiry if the saved token exists and its exp time has passed."""
    raw = read_saved_token(profile_name)
    if not raw:
        return None
    exp = token_expiry(raw)
    # Same 30s margin as cached_token: do not send a token that is about to expire.
    if exp is None or exp > time.time() + 30:
        return None
    return expiry_iso(raw)


def clear_cached_token(profile_name: str) -> None:
    from extract_auth_token import token_cache_path

    import lovescout.paths  # noqa: F401

    if not profile_name:
        return
    path = token_cache_path(profile_name)
    if path.is_file():
        path.unlink()


def cached_token(profile_name: str) -> str:
    from extract_auth_token import token_cache_path

    import lovescout.paths  # noqa: F401

    path = token_cache_path(profile_name)
    if not path.is_file():
        raise SessionExpired("No saved token. Extract again.")
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        raise SessionExpired("No saved token. Extract again.")
    exp = token_expiry(raw)
    if exp is not None and exp < time.time() + 30:
        raise SessionExpired("Session expired. Extract the auth token again.")
    return raw if raw.startswith("Bearer ") else f"Bearer {raw}"


def check_status(response: requests.Response) -> None:
    if response.status_code == 401:
        raise SessionExpired("Session expired. Extract the auth token again.")
