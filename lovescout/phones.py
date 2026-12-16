"""Match an email or profile name to a MoreLogin cloud phone."""
from __future__ import annotations

import lovescout.paths  # noqa: F401  (puts scripts/ on sys.path)
from morelogin_openapi import api_headers


class PhoneLookupError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def list_phones() -> list[dict]:
    """Return MoreLogin cloud phones (envName, envRemark, id, envStatus)."""
    try:
        base, headers = api_headers()
    except FileNotFoundError:
        raise PhoneLookupError("Missing .env file with MoreLogin credentials.") from None
    except KeyError as exc:
        missing = exc.args[0] if exc.args else "MoreLogin setting"
        raise PhoneLookupError(f"Missing {missing} in .env.") from None
    except Exception as exc:
        message = str(exc)
        if "oauth" in message.lower():
            raise PhoneLookupError(
                "MoreLogin login failed. Check MORELOGIN_APP_ID and MORELOGIN_API_KEY in .env."
            ) from None
        raise PhoneLookupError("Could not reach MoreLogin to list cloud phones.") from None

    import requests

    rows: list[dict] = []
    page_no = 1
    while page_no <= 20:
        try:
            page = requests.post(
                f"{base}/cloudphone/page",
                headers=headers,
                json={"pageNo": page_no, "pageSize": 50},
                timeout=60,
            ).json()
        except requests.RequestException:
            raise PhoneLookupError("Could not reach MoreLogin to list cloud phones.") from None
        if page.get("code") not in (0, None) and not (page.get("data") or {}).get("dataList"):
            if page.get("code") not in (0, None):
                raise PhoneLookupError("MoreLogin refused the cloud phone list.")
        data = page.get("data") or {}
        items = data.get("dataList") or []
        if not items:
            break
        for row in items:
            rows.append(
                {
                    "id": str(row.get("id") or ""),
                    "envName": (row.get("envName") or "").strip(),
                    "envRemark": (row.get("envRemark") or "").strip(),
                    "envStatus": row.get("envStatus"),
                }
            )
        pages = int(data.get("pages") or 1)
        if page_no >= pages:
            break
        page_no += 1
    return rows


def match_phone(label: str, profile_name: str, phones: list[dict]) -> dict:
    """Pick the cloud phone whose envName equals the profile name.

    Comparison is the full name only. ``lovescout24`` does not match
    ``lovescout24-test-1``.
    """
    named = [p for p in phones if p.get("envName")]
    wanted = (profile_name or label or "").strip()
    if not wanted:
        raise PhoneLookupError("Set the MoreLogin profile name and extract again.")
    exact = [p for p in named if p["envName"].lower() == wanted.lower()]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise PhoneLookupError(
            f"Several cloud phones are named {wanted!r}. Rename one in MoreLogin and try again."
        )
    raise PhoneLookupError(
        f"No cloud phone named {wanted!r}. The name must match the MoreLogin profile exactly."
    )
