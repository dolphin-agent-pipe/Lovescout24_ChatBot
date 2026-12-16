"""Send likes for one account using its saved token."""
from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable

import requests

import lovescout.paths  # noqa: F401
from lovescout.api import HOST, SessionExpired, cached_token, clear_cached_token, headers, saved_token_expired_at
from lovescout.blacklist import BlacklistUnavailable, contains as blacklist_contains
from lovescout.store import store, utc_now
from test_bulk_likes import fetch_recommended, fetch_swiper, like_user, search_bucket

Progress = Callable[[str], None]


def run_likes(profile_id: str, progress: Progress) -> None:
    profile = store.get(profile_id)
    if profile is None:
        return
    if profile.get("auth_status") != "ok":
        reason = profile.get("auth_reason") or "Extract a working auth token before sending likes."
        store.update(profile_id, likes_status="failed", likes_reason=reason, likes_at=utc_now())
        return

    target = int(profile.get("likes_target") or 200)
    token_name = profile.get("token_profile") or profile.get("profile_name") or ""
    try:
        auth = cached_token(token_name)
    except SessionExpired as exc:
        _expire(profile_id, str(exc))
        return

    try:
        blacklist_contains("__blacklist_ready__")
    except BlacklistUnavailable as exc:
        store.update(profile_id, likes_status="failed", likes_reason=str(exc), likes_at=utc_now())
        progress(str(exc))
        return

    progress(f"Sending up to {target} likes…")
    liked: set[str] = set()
    search_state: dict[str, list[str]] = defaultdict(list)
    ok = fail = mutual = skipped = 0
    likes_remaining: int | None = None
    empty_rounds = 0
    stop_reason = ""

    while ok < target:
        current = store.get(profile_id)
        if current is None or current.get("likes_status") == "off":
            stop_reason = "Stopped."
            break

        try:
            queue, source = _next_candidates(auth, dict(search_state))
        except SessionExpired as exc:
            _expire(profile_id, str(exc))
            _persist(
                profile_id,
                ok,
                fail,
                mutual,
                likes_remaining,
                "failed",
                str(exc),
            )
            return
        if not queue:
            empty_rounds += 1
            if empty_rounds >= 5:
                stop_reason = "No more people to like."
                break
            time.sleep(2.0)
            continue
        empty_rounds = 0
        progress_made = False

        for candidate in queue:
            if ok >= target:
                break
            user_id = str(candidate.get("userId") or candidate.get("uid") or "")
            if not user_id or user_id in liked:
                continue
            if blacklist_contains(user_id):
                skipped += 1
                liked.add(str(user_id))
                search_state[search_bucket(candidate)].append(str(user_id))
                progress_made = True
                progress(f"Skipped {skipped} already on the blacklist.")
                continue
            tracking = candidate.get("trackingId") or candidate.get("callId")
            try:
                status, data = like_user(auth, str(user_id), tracking)
            except Exception:
                fail += 1
                continue
            if status == 401:
                _expire(profile_id, "Session expired. Extract the auth token again.")
                _persist(profile_id, ok, fail, mutual, likes_remaining, "failed", "Session expired. Extract the auth token again.")
                return
            if status == 200 and isinstance(data, dict):
                ok += 1
                liked.add(str(user_id))
                bucket = search_bucket(candidate)
                search_state[bucket].append(str(user_id))
                if data.get("causedMutualMatch"):
                    mutual += 1
                remaining = data.get("likesRemaining")
                if remaining is not None:
                    likes_remaining = int(remaining)
                progress_made = True
                progress(f"Sent {ok} of {target} likes ({source}).")
                _persist(
                    profile_id,
                    ok,
                    fail,
                    mutual,
                    likes_remaining,
                    "running",
                    f"Sent {ok} of {target} ({source}).",
                )
                if likes_remaining is not None and likes_remaining <= 0:
                    stop_reason = "Like limit reached."
                    break
            else:
                fail += 1
            time.sleep(0.35)

        if stop_reason:
            break
        if not progress_made:
            empty_rounds += 1
            if empty_rounds >= 5:
                stop_reason = "No more people to like."
                break
            time.sleep(1.5)

    if ok >= target and not stop_reason:
        stop_reason = f"Sent {ok} likes."
    summary = _summary(ok, fail, mutual, likes_remaining, skipped, stop_reason or f"Sent {ok} likes.")
    final = "done" if ok > 0 else "failed"
    _persist(profile_id, ok, fail, mutual, likes_remaining, final, summary)
    progress(summary)


def _summary(ok: int, fail: int, mutual: int, remaining: int | None, skipped: int, reason: str) -> str:
    parts = [reason]
    if skipped:
        parts.append(f"{skipped} skipped, already on the blacklist.")
    if mutual:
        parts.append(f"{mutual} mutual.")
    if fail:
        parts.append(f"{fail} failed.")
    if remaining is not None:
        parts.append(f"{remaining} likes left on the account.")
    return " ".join(parts)


def _persist(
    profile_id: str,
    ok: int,
    fail: int,
    mutual: int,
    remaining: int | None,
    status: str,
    reason: str,
) -> None:
    fields = {
        "likes_status": status,
        "likes_sent": ok,
        "likes_failed": fail,
        "likes_mutual": mutual,
        "likes_remaining": remaining,
        "likes_reason": reason,
    }
    if status != "running":
        fields["likes_at"] = utc_now()
    store.update(profile_id, **fields)


def _next_candidates(auth: str, search_state: dict[str, list[str]]) -> tuple[list[dict], str]:
    queue = fetch_recommended(auth, search_state)
    if queue:
        return queue, "recommended"
    probe = requests.post(
        f"{HOST}/api/v3/search/recommended",
        headers=headers(auth),
        json={},
        timeout=60,
    )
    if probe.status_code == 401:
        raise SessionExpired("Session expired. Extract the auth token again.")
    queue = fetch_swiper(auth)
    if queue:
        return queue, "swiper"
    return [], ""


def _expire(profile_id: str, reason: str) -> None:
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    expired_at = saved_token_expired_at(name)
    clear_cached_token(name)
    store.mark_auth_failed(profile_id, reason, fail_likes=True)
    fields = {"likes_status": "failed", "likes_reason": reason, "likes_at": utc_now()}
    if expired_at:
        fields["token_expired_at"] = expired_at
    store.update(profile_id, **fields)
    if expired_at:
        from lovescout.matches_job import _schedule_extract

        _schedule_extract(profile_id)
