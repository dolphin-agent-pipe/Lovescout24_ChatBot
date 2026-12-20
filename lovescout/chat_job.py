"""Watch inboxes, open matches with no conversation, and reply after a new message."""
from __future__ import annotations

import importlib
import random
import threading
import time
import traceback
from datetime import datetime, timezone

import requests

from lovescout.api import (
    HOST,
    SessionExpired,
    cached_token,
    check_status,
    clear_cached_token,
    headers,
    saved_token_expired_at,
    token_subject,
)
from lovescout.blacklist import add as add_to_blacklist
from lovescout.proxy import ProxyUnavailable, proxies_for_phone
from lovescout.history import append_sent, remember
from lovescout.store import store, utc_now

POLL_SECONDS = 20
MESSAGE_DELAY_MIN = 8.0
MESSAGE_DELAY_MAX = 15.0


def chat_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        started = time.time()
        for profile in store.running_chats():
            if stop.is_set():
                break
            try:
                _poll_profile(profile["id"])
            except Exception:
                traceback.print_exc()
                if _still_on(profile["id"]):
                    store.update(
                        profile["id"],
                        chat_reason="Chat hit an unexpected error. It will keep watching.",
                    )
        remaining = POLL_SECONDS - (time.time() - started)
        if remaining > 0:
            stop.wait(remaining)


def _poll_profile(profile_id: str) -> None:
    profile = store.get(profile_id)
    if not _still_on(profile_id) or profile is None:
        return
    try:
        auth = _require_auth(profile)
    except SessionExpired as exc:
        _expire(profile_id, str(exc))
        return

    try:
        proxies = proxies_for_phone(str(profile.get("phone_id") or ""))
        conversations = list_conversations(auth, proxies)
    except ProxyUnavailable as exc:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=str(exc), chat_at=utc_now())
        return
    except SessionExpired as exc:
        _expire(profile_id, str(exc))
        return
    except requests.RequestException:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason="Could not reach LoveScout. Will retry.")
        return
    except RuntimeError as exc:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=_short(exc), chat_at=utc_now())
        return

    reply_mod = _load_reply()
    state = store.chat_state(profile_id)
    self_id = token_subject(auth)
    current: dict[str, tuple[dict, dict]] = {}
    for item in conversations:
        user_id = str(item.get("userId") or "")
        if not user_id:
            continue
        current[user_id] = (item, _signature(item))

    ready = bool(getattr(reply_mod, "REPLY_LOGIC_READY", False))
    was_ready = bool(state.get("logic_ready"))
    state["logic_ready"] = ready
    # First pass replies wherever the other person already spoke last,
    # including messages that arrived before Start.
    backlog = not state.get("backlog_done")
    if backlog or (ready and not was_ready):
        changed = list(current.keys())
    else:
        changed = [
            uid
            for uid, (_item, sig) in current.items()
            if state.get("snapshot", {}).get(uid) != sig
        ]
        for uid in list(state.get("unanswered") or {}):
            if uid not in changed and uid in current:
                changed.append(uid)
    changed.sort(key=lambda uid: current[uid][1].get("ts") or "", reverse=True)
    if backlog and ready and changed and _still_on(profile_id):
        store.update(
            profile_id,
            chat_reason="Replying where the other person wrote last.",
            chat_at=utc_now(),
        )

    all_kept = True
    for uid in changed:
        if not _still_on(profile_id):
            store.save_chat_state(profile_id, state)
            return
        item, sig = current[uid]
        try:
            keep = _consider(profile, auth, self_id, item, state, reply_mod)
        except SessionExpired as exc:
            store.save_chat_state(profile_id, state)
            _expire(profile_id, str(exc))
            return
        if keep:
            state.setdefault("snapshot", {})[uid] = sig
        else:
            all_kept = False
    state["seeded"] = True
    if backlog and all_kept:
        state["backlog_done"] = True

    # Drop threads that disappeared from the inbox snapshot so a later return is new.
    for uid in list(state.get("snapshot") or {}):
        if uid not in current:
            state["snapshot"].pop(uid, None)

    store.save_chat_state(profile_id, state)
    if _still_on(profile_id):
        current = store.get(profile_id) or {}
        reason = current.get("chat_reason") or ""
        if (
            reason == "Replying where the other person wrote last."
            or reason.startswith("Writing first to ")
            or reason.startswith("Wrote first to ")
        ):
            store.update(
                profile_id,
                chat_reason="Watching for new messages.",
                chat_at=utc_now(),
            )


def _consider(profile: dict, auth: str, self_id: str, item: dict, state: dict, reply_mod) -> bool:
    """Handle one changed thread. Return True to store the new inbox signature."""
    profile_id = profile["id"]
    user_id = str(item.get("userId") or "")
    handle = str(item.get("handle") or user_id)
    try:
        auth = _require_auth(profile)
        messages = fetch_thread(auth, user_id, proxies_for_phone(str(profile.get("phone_id") or "")))
    except SessionExpired:
        raise
    except ProxyUnavailable as exc:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=str(exc), chat_at=utc_now())
        return False
    except requests.RequestException:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=f"Could not read the chat with {handle}. Will retry.")
        return False

    latest = _newest(messages)
    if latest is None:
        if item.get("hasSentOrReceivedMessage"):
            return False
        return _open_match(profile, auth, item, state, reply_mod)
    if _is_ours(latest, self_id, state, user_id):
        state.setdefault("unanswered", {}).pop(user_id, None)
        return True

    text = _message_text(latest) or "(message without text)"
    preview = f"{handle}: {text[:80]}"
    if _still_on(profile_id):
        store.update(profile_id, chat_last_inbound=preview, chat_at=utc_now())

    ready = bool(getattr(reply_mod, "REPLY_LOGIC_READY", False))
    if not ready:
        state.setdefault("unanswered", {})[user_id] = _message_id(latest)
        if _still_on(profile_id):
            store.update(
                profile_id,
                chat_reason=f"New message from {handle}. Reply logic is not set yet, so nothing was sent.",
                chat_at=utc_now(),
            )
        return True

    history = _saved_history(profile_id, user_id, handle, messages, self_id, state)
    incoming = reply_mod.InboundMessage(
        email=profile.get("email") or "",
        profile_name=profile.get("profile_name") or "",
        other_user_id=user_id,
        other_handle=handle,
        message_id=_message_id(latest),
        text=_message_text(latest),
        history=history,
    )
    try:
        answer = reply_mod.generate_reply(incoming)
    except Exception as exc:
        if _still_on(profile_id):
            store.update(
                profile_id,
                chat_reason=f"Reply logic failed: {_short(exc)}",
                chat_at=utc_now(),
            )
        return False

    texts, cta = _reply_texts(answer)
    if not texts:
        state.setdefault("unanswered", {}).pop(user_id, None)
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=f"New message from {handle}. No reply was returned.", chat_at=utc_now())
        return True
    for reply_text in texts:
        if len(reply_text) > 2000:
            if _still_on(profile_id):
                store.update(
                    profile_id,
                    chat_reason=f"Reply to {handle} was longer than 2000 characters and was not sent.",
                    chat_at=utc_now(),
                )
            return False

    if not _still_on(profile_id):
        return False
    listed = add_to_blacklist(user_id, profile.get("email") or profile.get("profile_name") or "")
    for index, reply_text in enumerate(texts):
        if not _still_on(profile_id):
            return False
        delay = _reply_delay(reply_text, first=index == 0, cta=cta)
        if not _sleep_while_on(profile_id, delay):
            return False
        try:
            auth = _require_auth(profile)
            send_message(auth, user_id, reply_text, proxies_for_phone(str(profile.get("phone_id") or "")))
        except SessionExpired:
            raise
        except ProxyUnavailable as exc:
            if _still_on(profile_id):
                store.update(profile_id, chat_reason=str(exc), chat_at=utc_now())
            return False
        except requests.RequestException:
            if _still_on(profile_id):
                store.update(profile_id, chat_reason=f"Could not send a reply to {handle}. Will retry.", chat_at=utc_now())
            return False
        except RuntimeError as exc:
            if _still_on(profile_id):
                store.update(profile_id, chat_reason=f"LoveScout refused the reply to {handle}: {_short(exc)}", chat_at=utc_now())
            return False
        if hasattr(reply_mod, "note_sent"):
            reply_mod.note_sent(user_id, cta=cta)
        state.setdefault("last_sent", {})[user_id] = reply_text
        append_sent(profile_id, user_id, handle, reply_text, utc_now())
        if _still_on(profile_id):
            current = store.get(profile_id) or profile
            reason = f"Replied to {handle}."
            if not listed:
                reason = f"Replied to {handle}. Could not update the shared blacklist."
            store.update(
                profile_id,
                chat_replies=int(current.get("chat_replies") or 0) + 1,
                chat_last_reply=reply_text[:120],
                chat_reason=reason,
                chat_at=utc_now(),
            )
        if not cta and not _sleep_while_on(profile_id, random.uniform(MESSAGE_DELAY_MIN, MESSAGE_DELAY_MAX)):
            return False
    state.setdefault("unanswered", {}).pop(user_id, None)
    return True


def _open_match(profile: dict, auth: str, item: dict, state: dict, reply_mod) -> bool:
    """Send the first message when a match has no conversation yet."""
    profile_id = profile["id"]
    user_id = str(item.get("userId") or "")
    handle = str(item.get("handle") or user_id)
    if not _needs_opener(item):
        state.setdefault("unanswered", {}).pop(user_id, None)
        return True
    opened = state.setdefault("opened", {})
    if user_id in opened:
        return True
    maker = getattr(reply_mod, "first_message", None)
    if not callable(maker):
        return True
    text = str(maker(list(state.get("openers_used") or [])) or "").strip()
    if not text or len(text) > 2000:
        if _still_on(profile_id):
            store.update(
                profile_id,
                chat_reason=f"Could not write a first message to {handle}. Will retry.",
                chat_at=utc_now(),
            )
        return False
    if not _still_on(profile_id):
        return False
    store.update(profile_id, chat_reason=f"Writing first to {handle}.", chat_at=utc_now())
    delay = _reply_delay(text, first=True, cta=False)
    if not _sleep_while_on(profile_id, delay):
        return False
    listed = add_to_blacklist(user_id, profile.get("email") or profile.get("profile_name") or "")
    try:
        auth = _require_auth(profile)
        send_message(auth, user_id, text, proxies_for_phone(str(profile.get("phone_id") or "")))
    except SessionExpired:
        raise
    except ProxyUnavailable as exc:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=str(exc), chat_at=utc_now())
        return False
    except requests.RequestException:
        if _still_on(profile_id):
            store.update(profile_id, chat_reason=f"Could not write first to {handle}. Will retry.", chat_at=utc_now())
        return False
    except RuntimeError as exc:
        if _still_on(profile_id):
            store.update(
                profile_id,
                chat_reason=f"LoveScout refused the first message to {handle}: {_short(exc)}",
                chat_at=utc_now(),
            )
        return False
    opened[user_id] = text
    used = state.setdefault("openers_used", [])
    if text not in used:
        used.append(text)
    append_sent(profile_id, user_id, handle, text, utc_now())
    store.save_chat_state(profile_id, state)
    if _still_on(profile_id):
        current = store.get(profile_id) or profile
        reason = f"Wrote first to {handle}."
        if not listed:
            reason = f"Wrote first to {handle}. Could not update the shared blacklist."
        store.update(
            profile_id,
            chat_replies=int(current.get("chat_replies") or 0) + 1,
            chat_last_reply=text[:120],
            chat_reason=reason,
            chat_at=utc_now(),
        )
    if not _sleep_while_on(profile_id, random.uniform(MESSAGE_DELAY_MIN, MESSAGE_DELAY_MAX)):
        return False
    return True


def _reply_texts(answer: object) -> tuple[list[str], bool]:
    if answer is None:
        return [], False
    raw = getattr(answer, "texts", None)
    cta = bool(getattr(answer, "cta", False))
    if raw is None:
        raw = [answer]
    texts = [str(item).strip() for item in raw if str(item).strip()]
    return texts, cta


def _reply_delay(text: str, *, first: bool, cta: bool) -> float:
    if cta and not first:
        return random.uniform(20, 40)
    if cta:
        return random.uniform(8, 15)
    typing = min(12.0, random.uniform(1.5, 3.5) + len(text) * random.uniform(0.05, 0.10))
    return typing + random.uniform(MESSAGE_DELAY_MIN, MESSAGE_DELAY_MAX)


def _sleep_while_on(profile_id: str, seconds: float) -> bool:
    end = time.time() + max(0.0, seconds)
    while True:
        if not _still_on(profile_id):
            return False
        remaining = end - time.time()
        if remaining <= 0:
            return True
        time.sleep(min(0.5, remaining))


def list_conversations(auth: str, proxies: dict[str, str]) -> list[dict]:
    plans = [
        (
            14,
            {
                "matchType": 14,
                "includePendingMatches": "false",
                "includeSelfieVerificationStatus": "true",
            },
        ),
        (
            9,
            {
                "matchType": 9,
                "includePendingMatches": "false",
                "includeExpertConversations": "true",
                "includeSelfieVerificationStatus": "true",
            },
        ),
        (
            2,
            {
                "matchType": 2,
                "includeExpertConversations": "true",
                "includePendingMatches": "true",
                "includeDateDetailsStatus": "true",
                "includeSelfieVerificationStatus": "true",
            },
        ),
    ]
    last_error = ""
    messaged: list[dict] = []
    for match_type, params in plans[:2]:
        items, error = _pages(auth, params, proxies)
        if error:
            last_error = error
            continue
        usable = [item for item in items if _usable(item, match_type)]
        if usable:
            messaged = usable
            break

    match_items, match_error = _pages(auth, plans[2][1], proxies)
    if match_error:
        if messaged:
            return messaged
        raise RuntimeError(match_error or last_error or "Inbox request failed.")

    merged: dict[str, dict] = {}
    for item in messaged:
        user_id = str(item.get("userId") or "")
        if user_id:
            merged[user_id] = item
    for item in match_items:
        user_id = str(item.get("userId") or "")
        if not user_id or user_id in merged:
            continue
        if _needs_opener(item) or _usable(item, 2):
            merged[user_id] = item
    if not merged and last_error and not match_items:
        raise RuntimeError(last_error)
    return list(merged.values())


def _needs_opener(item: dict) -> bool:
    if not item.get("userId"):
        return False
    if item.get("isMatchHidden"):
        return False
    if item.get("isMatchActive") is False:
        return False
    if item.get("canSendMessage") is False:
        return False
    return not bool(item.get("hasSentOrReceivedMessage"))


def _pages(auth: str, params: dict, proxies: dict[str, str]) -> tuple[list[dict], str]:
    items: list[dict] = []
    for page in range(4):
        query = {"pageIndex": page, "pageSize": 50, **params}
        response = requests.get(
            f"{HOST}/api/presentation/matches",
            headers=headers(auth),
            params=query,
            timeout=60,
            proxies=proxies,
        )
        check_status(response)
        if response.status_code != 200:
            return [], f"Inbox request failed (HTTP {response.status_code})."
        data = response.json()
        block = data.get("matches") or {}
        page_items = block.get("items") or []
        items.extend(page_items)
        total = int(block.get("totalItems") or len(items))
        if not page_items or len(items) >= total:
            break
    return items, ""


def fetch_thread(auth: str, user_id: str, proxies: dict[str, str]) -> list[dict]:
    response = requests.get(
        f"{HOST}/api/messages",
        headers=headers(auth),
        params={"UserId": user_id, "PageIndex": 0, "PageSize": 30},
        timeout=60,
        proxies=proxies,
    )
    check_status(response)
    if response.status_code != 200:
        raise RuntimeError(f"HTTP {response.status_code}")
    data = response.json()
    if isinstance(data.get("items"), list):
        return data["items"]
    block = data.get("messages")
    if isinstance(block, dict) and isinstance(block.get("items"), list):
        return block["items"]
    return []


def send_message(auth: str, recipient: str, text: str, proxies: dict[str, str]) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    body = {
        "recipientUserId": recipient,
        "content": text,
        "deleteReceivedLike": False,
        "useFreeMessage": False,
        "senderClientEventTime": stamp,
    }
    response = requests.post(
        f"{HOST}/api/messages", headers=headers(auth), json=body, timeout=60, proxies=proxies
    )
    check_status(response)
    if response.status_code == 200:
        return
    body["useFreeMessage"] = True
    response = requests.post(
        f"{HOST}/api/messages", headers=headers(auth), json=body, timeout=60, proxies=proxies
    )
    check_status(response)
    if response.status_code != 200:
        detail = ""
        try:
            payload = response.json()
            detail = str(payload.get("message") or payload.get("error") or "")[:120]
        except Exception:
            detail = ""
        suffix = f" {detail}" if detail else ""
        raise RuntimeError(f"HTTP {response.status_code}.{suffix}")


def _usable(item: dict, match_type: int) -> bool:
    if not item.get("userId"):
        return False
    if match_type != 2:
        return True
    text = item.get("messageText") or item.get("matchText")
    return bool(text) or bool(item.get("isUnread"))


def _signature(item: dict) -> dict:
    return {
        "text": str(item.get("messageText") or item.get("matchText") or "")[:200],
        "unread": bool(item.get("isUnread")),
        "ts": str(item.get("lastInteractionDt") or ""),
    }


def _newest(messages: list[dict]) -> dict | None:
    if not messages:
        return None
    dated = [m for m in messages if m.get("sentDate")]
    if dated:
        return max(dated, key=lambda m: str(m.get("sentDate")))
    return messages[0]


def _message_text(message: dict) -> str:
    for key in ("content", "message", "messageText", "text"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _message_id(message: dict) -> str:
    for key in ("id", "interactionId", "messageId"):
        if message.get(key) is not None:
            return str(message[key])
    return ""


def _is_ours(message: dict, self_id: str, state: dict, user_id: str) -> bool:
    direction = message.get("direction")
    if direction in (1, "1", "Sent"):
        return True
    if direction in (2, "2", "Received"):
        return False
    sent = (state.get("last_sent") or {}).get(user_id)
    if sent and _message_text(message) == sent:
        return True
    sender = str(message.get("senderUserId") or "")
    if self_id and sender:
        return sender == self_id
    return False


def _saved_history(
    profile_id: str,
    user_id: str,
    handle: str,
    messages: list[dict],
    self_id: str,
    state: dict,
) -> list[dict[str, str]]:
    rows = []
    for message in messages:
        rows.append(
            {
                "id": _message_id(message),
                "role": "us" if _is_ours(message, self_id, state, user_id) else "them",
                "text": _message_text(message) or "[Medien]",
                "at": str(message.get("sentDate") or ""),
            }
        )
    saved = remember(profile_id, user_id, handle, rows)
    return [{"role": item["role"], "text": item["text"]} for item in saved][-40:]


def _require_auth(profile: dict) -> str:
    """Read the saved token and refuse it when its expiry has passed."""
    token_name = profile.get("token_profile") or profile.get("profile_name") or ""
    return cached_token(token_name)


def _still_on(profile_id: str) -> bool:
    profile = store.get(profile_id)
    return bool(profile and profile.get("chat_status") == "running" and profile.get("auth_status") == "ok")


def _expire(profile_id: str, reason: str) -> None:
    profile = store.get(profile_id) or {}
    name = profile.get("token_profile") or profile.get("profile_name") or ""
    expired_at = saved_token_expired_at(name)
    clear_cached_token(name)
    # Only a token that ran out of time should resume chat after the next extract.
    # A 401 while the token is still valid is a rejected session.
    store.mark_auth_failed(profile_id, reason, resume_chat=bool(expired_at))
    if expired_at:
        store.update(profile_id, token_expired_at=expired_at)
        from lovescout.matches_job import _schedule_extract

        _schedule_extract(profile_id)


def _load_reply():
    import lovescout.conversation as conversation_mod
    import lovescout.reply as reply_mod

    importlib.reload(conversation_mod)
    return importlib.reload(reply_mod)


def _short(exc: BaseException) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    if "eyJ" in text:
        return "auth error"
    return text[:160]
