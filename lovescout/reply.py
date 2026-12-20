"""AI chat reply hook.

The worker calls ``generate_reply`` after someone else sends a new message.
Return the texts to send, or None to leave the thread unanswered.

The worker reloads this module on each poll, so reply changes apply without a restart.
"""
from __future__ import annotations

from dataclasses import dataclass


REPLY_LOGIC_READY = True


@dataclass(frozen=True)
class InboundMessage:
    """One new message from the other person."""

    email: str
    profile_name: str
    other_user_id: str
    other_handle: str
    message_id: str
    text: str
    history: list[dict[str, str]]


@dataclass(frozen=True)
class Outbound:
    """Texts to send now. ``cta`` marks the closing lines sent after nine replies."""

    texts: list[str]
    cta: bool = False


def first_message(used: list[str] | None = None) -> str:
    """Return the first text for a match with no conversation yet."""
    from lovescout.conversation import first_message as _first_message

    return _first_message(used)


def generate_reply(message: InboundMessage) -> Outbound | None:
    """Return the reply texts, or None to skip.

    ``history`` is oldest-first, each item ``{"role": "them"|"us", "text": "..."}``.
    ``message.text`` is the latest inbound text.
    """
    from lovescout.conversation import next_outbound

    return next_outbound(message)


def note_sent(other_user_id: str, *, cta: bool) -> None:
    from lovescout.conversation import note_sent as _note_sent

    _note_sent(other_user_id, cta=cta)
