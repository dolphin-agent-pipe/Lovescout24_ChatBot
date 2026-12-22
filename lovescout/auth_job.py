"""Extract a LoveScout auth token from a logged-in cloud phone."""
from __future__ import annotations

import time
from collections.abc import Callable

import requests

import lovescout.paths  # noqa: F401
from extract_auth_token import (
    launch_lovescout,
    scrape_token,
    token_cache_path,
)
from lovescout.api import expiry_iso
from lovescout.phones import PhoneLookupError, list_phones, match_phone
from lovescout.store import store, utc_now
from morelogin_openapi import api_headers, ensure_phone_ready, power_off

Progress = Callable[[str], None]

NOT_SIGNED_IN = (
    "Blocked. Not signed in. Log in on this cloud phone, then get the token."
)


class AuthFailure(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def run_auth(profile_id: str, progress: Progress) -> None:
    profile = store.get(profile_id)
    if profile is None:
        return
    progress("Looking up the cloud phone…")
    try:
        phones = list_phones()
        phone = match_phone(profile["email"], profile.get("profile_name") or "", phones)
    except PhoneLookupError as exc:
        _fail(profile_id, exc.reason)
        return

    profile_name = phone["envName"]
    phone_id = phone["id"]
    previous_phone = str(profile.get("phone_id") or "")
    store.update(
        profile_id,
        profile_name=profile_name,
        phone_id=phone_id,
        token_profile=profile_name,
    )
    progress(f"Cloud phone {profile_name}. Checking the proxy…")
    try:
        from lovescout.proxy import ProxyUnavailable, ensure_phone_proxy

        if ensure_phone_proxy(phone_id):
            progress("Cloud phone proxy was already used. Set a new one.")
    except ProxyUnavailable as exc:
        _fail(profile_id, str(exc))
        return
    except Exception:
        _fail(profile_id, "Could not update the cloud phone proxy.")
        return

    progress(f"Cloud phone {profile_name}. Checking power…")

    try:
        base, headers = api_headers()
    except Exception as exc:
        _fail(profile_id, _public_error(exc))
        return

    try:
        ensure_phone_ready(
            base,
            headers,
            phone_id,
            allow_power_on=True,
            log=lambda m: progress(_boot_message(m)),
        )
    except TimeoutError:
        _fail(
            profile_id,
            "Cloud phone did not finish starting within 10 minutes. Try again once it is on.",
        )
        return
    except Exception as exc:
        _fail(profile_id, _public_error(exc))
        return

    token: str | None = None
    try:
        for attempt in range(1, 4):
            progress(f"Opening LoveScout (attempt {attempt} of 3)…")
            launch_lovescout(base, headers, phone_id, log=lambda _m: None)
            progress("Reading the auth token from the app…")
            token = scrape_token(base, headers, phone_id)
            if token:
                break
            time.sleep(5)
    except Exception as exc:
        _fail(profile_id, _public_error(exc))
        return

    if not token:
        _fail(profile_id, NOT_SIGNED_IN + _close_phone(phone_id), clear_cache=True)
        store.update(
            profile_id,
            account_status="blocked",
            inactive_at=utc_now(),
            chat_resume=False,
        )
        return

    from lovescout.api import token_expiry
    import time

    exp = token_expiry(token)
    from lovescout.api import STOP_MARGIN_SEC

    if exp is not None and exp <= time.time() + STOP_MARGIN_SEC:
        when = expiry_iso(token) or "unknown time"
        _fail(
            profile_id,
            f"Blocked. The token on the phone expired at {when}. Log in again. It was not sent to LoveScout."
            + _close_phone(phone_id),
            clear_cache=True,
        )
        store.update(
            profile_id,
            token_expired_at=expiry_iso(token),
            account_status="blocked",
            inactive_at=utc_now(),
            token_refresh_at=None,
        )
        return

    progress("Checking the token with LoveScout…")
    try:
        status = _verify(token, phone_id)
    except Exception as exc:
        from lovescout.proxy import ProxyUnavailable

        if isinstance(exc, ProxyUnavailable):
            _fail(profile_id, str(exc) + " The phone was left on.")
            return
        if isinstance(exc, requests.RequestException):
            _fail(profile_id, "Could not reach LoveScout to check the token. Try again. The phone was left on.")
            return
        raise

    if status != 200:
        reason = _reject_reason(status)
        if status == 401:
            reason += _close_phone(phone_id)
            _fail(profile_id, reason, clear_cache=True)
            store.update(
                profile_id,
                account_status="blocked",
                inactive_at=utc_now(),
                chat_resume=False,
            )
            return
        _fail(profile_id, reason, clear_cache=True)
        return

    token_cache_path(profile_name).write_text(token, encoding="utf-8")
    try:
        from lovescout.proxy import mark_proxy_used

        mark_proxy_used(phone_id)
    except Exception:
        pass
    off_note = ""
    try:
        progress("Token saved. Powering the phone off…")
        power_off(base, headers, phone_id)
    except Exception:
        off_note = " Turn the cloud phone off in MoreLogin when you are done."

    store.update(
        profile_id,
        auth_status="ok",
        auth_reason="Token saved." + off_note,
        auth_at=utc_now(),
        auth_expires_at=expiry_iso(token),
        token_expired_at=None,
        token_refresh_at=None,
        account_status="active",
        inactive_at=None,
        profile_name=profile_name,
        phone_id=phone_id,
        token_profile=profile_name,
    )
    if previous_phone and previous_phone != str(phone_id):
        store.update(
            profile_id,
            chat_resume=False,
            chat_status="off",
            chat_reason="Phone changed. Start chat again.",
        )
    progress("Loading the match count…")
    try:
        from lovescout.matches_job import refresh_profile

        refresh_profile(profile_id)
    except Exception:
        pass
    store.resume_chat_after_token(profile_id)
    current = store.get(profile_id) or {}
    target = int(current.get("likes_target") or 200)
    sent = int(current.get("likes_sent") or 0)
    if current.get("likes_resume") and sent < target:
        from lovescout.runner import runner

        runner.enqueue_likes(profile_id)


def _verify(token: str, phone_id: str) -> int:
    from lovescout.proxy import proxies_for_phone

    response = requests.post(
        "https://g3.match.com/api/v3/search/recommended",
        headers={
            "Authorization": token if token.startswith("Bearer ") else f"Bearer {token}",
            "sitecode": "41",
            "User-Agent": "de.friendscout24.android.messaging/26.22.00 Android/15 (Google; resolution 1080x2400)",
            "UMID": "99883038-683c-4f44-bb1a-a7fdbb20b068",
            "Accept-Language": "de-DE",
            "Content-Type": "application/json",
        },
        json={},
        timeout=60,
        proxies=proxies_for_phone(phone_id),
    )
    return response.status_code


def _reject_reason(status: int) -> str:
    if status == 401:
        return (
            "Blocked. LoveScout rejected the session. "
            "Log in on the cloud phone, then get the token."
        )
    if status == 426:
        return "LoveScout requires an app update before this session can be used. The phone was left on."
    return f"LoveScout rejected the session (HTTP {status}). The phone was left on."


def _close_phone(phone_id: str) -> str:
    if not phone_id:
        return " The cloud phone could not be turned off."
    try:
        base, headers = api_headers()
        power_off(base, headers, phone_id)
        return " The cloud phone was turned off."
    except Exception:
        return " Turn the cloud phone off in MoreLogin."


def _fail(profile_id: str, reason: str, *, clear_cache: bool = False) -> None:
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    if clear_cache and name:
        _clear_cache(name)
    fields: dict = {
        "auth_status": "failed",
        "auth_reason": reason,
        "auth_at": utc_now(),
        "auth_expires_at": None,
    }
    if profile.get("chat_status") == "running":
        fields["chat_status"] = "off"
        fields["chat_reason"] = "Paused while the token updates."
        fields["chat_resume"] = True
    store.update(profile_id, **fields)


def _clear_cache(profile_name: str) -> None:
    path = token_cache_path(profile_name)
    if path.is_file():
        path.unlink()


def _boot_message(log_line: str) -> str:
    text = log_line.lower()
    if "poweron" in text or "starting cloud phone" in text:
        return "Starting the cloud phone…"
    if "booting" in text or "waiting for boot" in text:
        return "Waiting for the cloud phone to finish starting…"
    if "boot completed" in text or "cloud phone ready" in text:
        return "Cloud phone is on."
    return "Checking the cloud phone…"


def _public_error(exc: BaseException) -> str:
    if isinstance(exc, AuthFailure):
        return exc.reason
    if isinstance(exc, PhoneLookupError):
        return exc.reason
    message = str(exc).strip() or exc.__class__.__name__
    lowered = message.lower()
    if "eyj" in lowered:
        return "Auth token error. Extract again."
    if "oauth" in lowered:
        return "MoreLogin login failed. Check the API credentials in .env."
    if "poweron" in lowered:
        return "Could not start the cloud phone."
    if "launch failed" in lowered:
        return "Could not open LoveScout on the cloud phone."
    if "not running" in lowered or "envstatus" in lowered:
        return "Cloud phone is off and could not be started."
    if len(message) > 180:
        message = message[:180] + "…"
    return message
