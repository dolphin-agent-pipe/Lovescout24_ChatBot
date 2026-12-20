"""Refresh each saved session's mutual match count every 2 minutes."""
from __future__ import annotations

import threading
import traceback

import requests

from lovescout.api import HOST, expiry_iso, headers, read_saved_token, saved_token_expired_at, token_expiry
from lovescout.proxy import ProxyUnavailable, proxies_for_phone
from lovescout.store import store, utc_now

INTERVAL_SEC = 120
AUTO_EXTRACT_GAP_SEC = 600
SEND_MARGIN_SEC = 30


def _send_after() -> float:
    import time

    return time.time() + SEND_MARGIN_SEC


def match_count_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            refresh_all()
        except Exception:
            traceback.print_exc()
        if stop.wait(INTERVAL_SEC):
            return


def refresh_all() -> None:
    for profile in store.public_profiles():
        if profile.get("auth_status") in ("queued", "running"):
            continue
        token_name = profile.get("token_profile") or profile.get("profile_name") or ""
        file_expired = saved_token_expired_at(token_name)
        if file_expired:
            _handle_expired(profile, file_expired)
            continue
        if profile.get("token_expired_at") and not read_saved_token(token_name):
            _handle_expired(profile, str(profile["token_expired_at"]))
            continue
        if profile.get("auth_status") == "ok":
            refresh_profile(profile["id"])


def _handle_expired(profile: dict, expired_at: str) -> None:
    profile_id = profile["id"]
    queued = _schedule_extract(profile_id)
    current = store.get(profile_id) or profile
    fields: dict = {"token_expired_at": expired_at}
    if queued or current.get("auth_status") in ("queued", "running"):
        fields["match_count_reason"] = "Token expired. Extracting a new one."
    else:
        fields["match_count_reason"] = "Token expired. It was not sent to LoveScout."
    if profile.get("chat_status") == "running":
        fields["chat_status"] = "off"
        fields["chat_reason"] = "Paused while the token updates."
        fields["chat_resume"] = True
    store.update(profile_id, **fields)


def refresh_profile(profile_id: str) -> None:
    profile = store.get(profile_id)
    if profile is None or profile.get("auth_status") != "ok":
        return
    token_name = profile.get("token_profile") or profile.get("profile_name") or ""
    auth = read_saved_token(token_name)
    if not auth:
        store.update(
            profile_id,
            match_count_reason="No saved token. Extract again.",
            match_count_at=utc_now(),
        )
        return
    exp = token_expiry(auth)
    if exp is None or exp <= _send_after():
        if exp is None:
            store.update(
                profile_id,
                match_count_reason="Token expiry could not be read. It was not sent to LoveScout.",
                match_count_at=utc_now(),
            )
            return
        _handle_expired(profile, expiry_iso(auth) or saved_token_expired_at(token_name) or "")
        return
    try:
        proxies = proxies_for_phone(str(profile.get("phone_id") or ""))
        response = requests.get(
            f"{HOST}/api/matches/counts",
            headers=headers(auth),
            timeout=60,
            proxies=proxies,
        )
    except ProxyUnavailable as exc:
        store.update(
            profile_id,
            match_count_reason=str(exc),
            match_count_at=utc_now(),
        )
        return
    except requests.RequestException:
        store.update(
            profile_id,
            match_count_reason="Could not reach LoveScout. Will retry in 2 minutes.",
            match_count_at=utc_now(),
        )
        return
    if response.status_code in (401, 403):
        _reject_session(profile_id, response.status_code)
        return
    if response.status_code < 200 or response.status_code >= 300:
        _mark_inactive(profile_id, response.status_code)
        return
    payload = response.json()
    raw = payload.get("matches")
    try:
        count = int(raw)
    except (TypeError, ValueError):
        store.update(
            profile_id,
            match_count_reason="LoveScout did not return a match count.",
            match_count_at=utc_now(),
        )
        return
    store.update(
        profile_id,
        account_status="active",
        inactive_at=None,
        token_expired_at=None,
        match_count=count,
        match_count_at=utc_now(),
        match_count_reason="",
    )


def _reject_session(profile_id: str, status: int) -> None:
    """Stop using a token LoveScout refused before its expiry."""
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    from lovescout.api import clear_cached_token

    clear_cached_token(name)
    reason = (
        f"LoveScout rejected the session (HTTP {status}). "
        "The token had not expired. It will not be sent again."
    )
    store.mark_auth_failed(profile_id, reason, resume_chat=False)
    already = profile.get("account_status") == "inactive" and profile.get("inactive_at")
    fields = {
        "account_status": "inactive",
        "inactive_at": profile.get("inactive_at") if already else utc_now(),
        "match_count": None,
        "match_count_reason": reason,
        "match_count_at": utc_now(),
    }
    if profile.get("chat_status") == "running":
        fields["chat_status"] = "off"
        fields["chat_reason"] = "Stopped after LoveScout rejected the session."
        fields["chat_resume"] = False
    store.update(profile_id, **fields)


def _mark_inactive(profile_id: str, status: int) -> None:
    profile = store.get(profile_id) or {}
    already = profile.get("account_status") == "inactive" and profile.get("inactive_at")
    fields = {
        "account_status": "inactive",
        "inactive_at": profile.get("inactive_at") if already else utc_now(),
        "match_count": None,
        "match_count_reason": f"Inactive. LoveScout returned HTTP {status}.",
        "match_count_at": utc_now(),
    }
    if profile.get("chat_status") == "running":
        fields["chat_status"] = "off"
        fields["chat_reason"] = "Inactive."
        fields["chat_resume"] = False
    store.update(profile_id, **fields)


def _schedule_extract(profile_id: str) -> bool:
    profile = store.get(profile_id)
    if profile is None or profile.get("auth_status") in ("queued", "running"):
        return False
    if _auto_extract_recent(profile.get("auth_auto_at")) and not profile.get("likes_resume"):
        return False
    store.update(profile_id, auth_auto_at=utc_now())
    from lovescout.runner import runner

    return runner.enqueue_auth(profile_id) is None


def _auto_extract_recent(stamp: str | None) -> bool:
    if not stamp:
        return False
    from datetime import datetime, timezone

    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - when).total_seconds()
    return age < AUTO_EXTRACT_GAP_SEC


