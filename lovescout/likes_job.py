"""Send likes for one account using its saved token."""
from __future__ import annotations

import random
import time
from collections import defaultdict
from collections.abc import Callable

import requests

import lovescout.paths  # noqa: F401
from lovescout.api import HOST, SessionExpired, cached_token, clear_cached_token, headers, saved_token_expired_at
from lovescout.proxy import ProxyUnavailable, proxies_for_phone
from lovescout.blacklist import BlacklistUnavailable, contains as blacklist_contains
from lovescout.store import store, utc_now
from test_bulk_likes import dislike_user, fetch_recommended, fetch_swiper, like_user, search_bucket

Progress = Callable[[str], None]
LIKE_PAUSE_MIN_SEC = 2.0
LIKE_PAUSE_MAX_SEC = 4.0
DISLIKE_CHANCE = 0.25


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
        sent = int(profile.get("likes_sent") or 0)
        if 0 < sent < target:
            store.update(profile_id, likes_resume=True)
        _expire(profile_id, str(exc))
        return
    try:
        proxies = proxies_for_phone(str(profile.get("phone_id") or ""))
    except ProxyUnavailable as exc:
        store.update(profile_id, likes_status="failed", likes_reason=str(exc), likes_at=utc_now())
        progress(str(exc))
        return

    try:
        blacklist_contains("__blacklist_ready__")
    except BlacklistUnavailable as exc:
        store.update(profile_id, likes_status="failed", likes_reason=str(exc), likes_at=utc_now())
        progress(str(exc))
        return

    resume = _should_resume(profile, target)
    ok = int(profile.get("likes_sent") or 0) if resume else 0
    fail = int(profile.get("likes_failed") or 0) if resume else 0
    mutual = int(profile.get("likes_mutual") or 0) if resume else 0
    likes_remaining = profile.get("likes_remaining") if resume else None
    if likes_remaining is not None:
        likes_remaining = int(likes_remaining)
    store.update(profile_id, likes_resume=False)
    if resume:
        progress(f"Continuing from {ok} of {target} likes…")
    else:
        progress(f"Sending up to {target} likes…")
    liked: set[str] = set()
    search_state: dict[str, list[str]] = defaultdict(list)
    disliked = blacklisted = 0
    empty_rounds = 0
    stop_reason = ""
    hard_fail = False
    transport_fails = 0

    while ok < target:
        if _stop_requested(profile_id):
            stop_reason = "Stopped."
            break

        if saved_token_expired_at(token_name) or _token_due(auth):
            _pause_for_token(profile_id, ok, fail, mutual, likes_remaining)
            return
        try:
            queue, source = _next_candidates(auth, dict(search_state), proxies)
        except SessionExpired as exc:
            if saved_token_expired_at(token_name) or _token_due(auth):
                _pause_for_token(profile_id, ok, fail, mutual, likes_remaining)
                return
            else:
                reason = (
                    f"LoveScout rejected the session after {ok} likes. "
                    "The token had not expired."
                )
                _reject(profile_id, reason)
            _persist(profile_id, ok, fail, mutual, likes_remaining, "failed", reason)
            return
        except requests.RequestException:
            transport_fails += 1
            fail += 1
            if transport_fails >= 3:
                reason = f"Could not reach LoveScout through the phone proxy after {ok} likes. Stopped."
                _persist(profile_id, ok, fail, mutual, likes_remaining, "failed", reason)
                progress(reason)
                return
            if not _pause(profile_id, 2.0):
                stop_reason = "Stopped."
                break
            continue
        if _stop_requested(profile_id):
            stop_reason = "Stopped."
            break
        if not queue:
            empty_rounds += 1
            if empty_rounds >= 5:
                stop_reason = "No more people to like."
                break
            if not _pause(profile_id, 2.0):
                stop_reason = "Stopped."
                break
            continue
        empty_rounds = 0
        progress_made = False

        for candidate in queue:
            if ok >= target:
                break
            if _stop_requested(profile_id):
                stop_reason = "Stopped."
                break
            user_id = str(candidate.get("userId") or candidate.get("uid") or "")
            if not user_id or user_id in liked:
                continue
            tracking = candidate.get("trackingId") or candidate.get("callId")
            try:
                listed = blacklist_contains(user_id)
            except BlacklistUnavailable:
                if not _pause(profile_id, 2.0):
                    stop_reason = "Stopped."
                    break
                try:
                    listed = blacklist_contains(user_id)
                except BlacklistUnavailable as exc:
                    stop_reason = str(exc)
                    hard_fail = True
                    break
            send_dislike = listed or random.random() < DISLIKE_CHANCE
            try:
                if send_dislike:
                    status, data = dislike_user(auth, str(user_id), tracking, proxies)
                else:
                    status, data = like_user(auth, str(user_id), tracking, proxies)
            except Exception:
                fail += 1
                transport_fails += 1
                if transport_fails >= 3:
                    stop_reason = "Could not reach LoveScout. Stopped."
                    hard_fail = True
                    break
                if not _pause(profile_id, 2.0):
                    stop_reason = "Stopped."
                    break
                continue
            transport_fails = 0
            if status == 401 and (saved_token_expired_at(token_name) or _token_due(auth)):
                _pause_for_token(profile_id, ok, fail, mutual, likes_remaining)
                return
            if status in (401, 403):
                reason = _blocked_reason(status, data, ok)
                _reject(profile_id, reason)
                _persist(profile_id, ok, fail, mutual, likes_remaining, "failed", reason)
                return
            if send_dislike:
                if status != 200:
                    stop_reason = _stopped_reason(status, data if isinstance(data, dict) else None, ok)
                    hard_fail = True
                    break
                disliked += 1
                if listed:
                    blacklisted += 1
                liked.add(str(user_id))
                search_state[search_bucket(candidate)].append(str(user_id))
                progress_made = True
                if listed:
                    note = (
                        f"Sent {ok} of {target} likes ({source}). "
                        f"Disliked {blacklisted} already on the blacklist."
                    )
                else:
                    note = f"Disliked 1. Sent {ok} of {target} likes ({source})."
                progress(note)
                _persist(profile_id, ok, fail, mutual, likes_remaining, "running", note)
                if not _pause(profile_id, random.uniform(LIKE_PAUSE_MIN_SEC, LIKE_PAUSE_MAX_SEC)):
                    stop_reason = "Stopped."
                    break
                continue
            if status != 200 or not isinstance(data, dict):
                stop_reason = _stopped_reason(status, data, ok)
                hard_fail = True
                break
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
            if not _pause(profile_id, random.uniform(LIKE_PAUSE_MIN_SEC, LIKE_PAUSE_MAX_SEC)):
                stop_reason = "Stopped."
                break

        if stop_reason:
            break
        if not progress_made:
            empty_rounds += 1
            if empty_rounds >= 5:
                stop_reason = "No more people to like."
                break
            if not _pause(profile_id, 1.5):
                stop_reason = "Stopped."
                break

    if stop_reason == "Stopped." or _stop_requested(profile_id):
        summary = _summary(ok, fail, mutual, likes_remaining, blacklisted, disliked, f"Stopped after {ok} likes.")
        _persist(profile_id, ok, fail, mutual, likes_remaining, "off", summary)
        store.update(profile_id, likes_resume=False)
        progress(summary)
        return
    if ok >= target and not stop_reason:
        stop_reason = f"Sent {ok} likes."
    summary = _summary(ok, fail, mutual, likes_remaining, blacklisted, disliked, stop_reason or f"Sent {ok} likes.")
    final = "failed" if hard_fail or ok == 0 else "done"
    _persist(profile_id, ok, fail, mutual, likes_remaining, final, summary)
    store.update(profile_id, likes_resume=False)
    progress(summary)


def _summary(
    ok: int,
    fail: int,
    mutual: int,
    remaining: int | None,
    blacklisted: int,
    disliked: int,
    reason: str,
) -> str:
    parts = [reason]
    if disliked:
        parts.append(f"{disliked} disliked.")
    if blacklisted:
        parts.append(f"{blacklisted} already on the blacklist.")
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
    current = store.get(profile_id) or {}
    if current.get("likes_status") == "off" and status == "running":
        status = "off"
        reason = current.get("likes_reason") or "Stopping…"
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


def _next_candidates(
    auth: str,
    search_state: dict[str, list[str]],
    proxies: dict[str, str],
) -> tuple[list[dict], str]:
    queue = fetch_recommended(auth, search_state, proxies)
    if queue:
        return queue, "recommended"
    probe = requests.post(
        f"{HOST}/api/v3/search/recommended",
        headers=headers(auth),
        json={},
        timeout=60,
        proxies=proxies,
    )
    if probe.status_code == 401:
        raise SessionExpired("Session expired. Extract the auth token again.")
    queue = fetch_swiper(auth, proxies)
    if queue:
        return queue, "swiper"
    return [], ""


def _response_detail(data: dict | None) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("message", "error", "title", "detail", "errorMessage"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:160]
    errors = data.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, str) and first.strip():
            return " ".join(first.split())[:160]
        if isinstance(first, dict):
            return _response_detail(first)
    return ""


def _blocked_reason(status: int, data: dict | None, sent: int) -> str:
    reason = (
        f"LoveScout rejected this account (HTTP {status}) after {sent} likes. "
        "The token had not expired."
    )
    detail = _response_detail(data)
    if detail:
        reason = f"{reason} {detail}"
    return reason


def _stopped_reason(status: int, data: dict | None, sent: int) -> str:
    if status == 429:
        reason = f"LoveScout rate limited likes (HTTP 429) after {sent} likes. Stopped."
    else:
        reason = f"LoveScout returned HTTP {status} after {sent} likes. Stopped."
    detail = _response_detail(data if isinstance(data, dict) else None)
    if detail:
        reason = f"{reason} {detail}"
    return reason


def _reject(profile_id: str, reason: str) -> None:
    """Server refused a token that had not expired. Do not send it again."""
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    clear_cached_token(name)
    store.mark_auth_failed(profile_id, reason, fail_likes=True, resume_chat=False)
    store.update(
        profile_id,
        account_status="inactive",
        inactive_at=profile.get("inactive_at") or utc_now(),
    )


def _should_resume(profile: dict, target: int) -> bool:
    sent = int(profile.get("likes_sent") or 0)
    if sent <= 0 or sent >= target:
        return False
    if profile.get("likes_resume"):
        return True
    reason = str(profile.get("likes_reason") or "")
    status = profile.get("likes_status")
    if status not in ("failed", "off"):
        return False
    lowered = reason.lower()
    if "rejected" in lowered or "had not expired" in lowered:
        return False
    return True


def _stop_requested(profile_id: str) -> bool:
    current = store.get(profile_id)
    return current is None or current.get("likes_status") == "off"


def _pause(profile_id: str, seconds: float) -> bool:
    """Wait, and return False if likes were stopped."""
    end = time.time() + max(0.0, seconds)
    while True:
        if _stop_requested(profile_id):
            return False
        remaining = end - time.time()
        if remaining <= 0:
            return True
        time.sleep(min(0.25, remaining))


def _token_due(auth: str) -> bool:
    from lovescout.api import token_expiry
    import time

    exp = token_expiry(auth)
    return exp is not None and exp <= time.time() + 30


def _pause_for_token(
    profile_id: str,
    ok: int,
    fail: int,
    mutual: int,
    likes_remaining: int | None,
) -> None:
    reason = "Session expired. Extracting a new token, then likes continue."
    store.update(profile_id, likes_resume=True)
    _persist(profile_id, ok, fail, mutual, likes_remaining, "failed", reason)
    _expire(profile_id, reason)


def _expire(profile_id: str, reason: str) -> None:
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    expired_at = saved_token_expired_at(name)
    if expired_at:
        store.update(profile_id, likes_resume=True)
        from lovescout.matches_job import pause_for_refresh

        pause_for_refresh(profile_id, expired_at)
        return
    resume_likes = bool((store.get(profile_id) or {}).get("likes_resume"))
    clear_cached_token(name)
    store.mark_auth_failed(profile_id, reason, fail_likes=True, resume_chat=False)
    store.update(
        profile_id,
        likes_status="failed",
        likes_reason=reason,
        likes_at=utc_now(),
    )
    if resume_likes:
        from lovescout.matches_job import _schedule_extract

        _schedule_extract(profile_id)
