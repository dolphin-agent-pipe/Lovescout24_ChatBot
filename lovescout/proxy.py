"""Send LoveScout API traffic through the MoreLogin phone profile proxy."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote

import requests

import lovescout.paths  # noqa: F401  (puts scripts/ on sys.path)
from lovescout.paths import DATA, ROOT
from morelogin_openapi import api_headers, phone_info

CACHE_SEC = 120
PROXY_LIST = ROOT / "proxy" / "proxies.txt"
USED_PATH = DATA / "used_proxies.json"
_lock = threading.Lock()
_cache: dict[str, tuple[float, dict[str, str]]] = {}


class ProxyUnavailable(RuntimeError):
    """The cloud phone has no usable proxy, so the API call was not sent."""


def proxies_for_phone(phone_id: str) -> dict[str, str]:
    phone_id = str(phone_id or "").strip()
    if not phone_id:
        raise ProxyUnavailable("No cloud phone is linked. Extract the token again.")
    now = time.time()
    with _lock:
        cached = _cache.get(phone_id)
        if cached and now - cached[0] < CACHE_SEC:
            return dict(cached[1])
    proxies = _load(phone_id)
    with _lock:
        _cache[phone_id] = (time.time(), proxies)
    return dict(proxies)


def ensure_phone_proxy(phone_id: str) -> bool:
    """Before token extract, replace the phone proxy when that proxy was already used.

    Returns True when the phone proxy was changed. The proxy is recorded only
    after token extract uses it.
    """
    phone_id = str(phone_id or "").strip()
    if not phone_id:
        raise ProxyUnavailable("No cloud phone is linked. Extract the token again.")
    with _lock:
        used = _read_used()
        my_key = _phone_proxy_key(phone_id)
        if my_key and my_key not in used:
            return False
        choice = _next_working(used)
        _set_proxy(phone_id, choice)
        _cache.pop(phone_id, None)
        return True


def mark_proxy_used(phone_id: str) -> None:
    """Record the phone's current proxy after token extract has used it."""
    phone_id = str(phone_id or "").strip()
    if not phone_id:
        return
    key = _phone_proxy_key(phone_id)
    if not key:
        return
    with _lock:
        used = _read_used()
        if key not in used:
            used[key] = {"phone_id": phone_id}
            _write_used(used)


def _load(phone_id: str) -> dict[str, str]:
    try:
        base, headers = api_headers()
        info = phone_info(base, headers, phone_id)
    except Exception as exc:
        raise ProxyUnavailable("Could not read the cloud phone proxy from MoreLogin.") from exc
    proxy = info.get("proxy")
    if not isinstance(proxy, dict):
        raise ProxyUnavailable("This cloud phone has no proxy. Set one in MoreLogin.")
    url = _proxy_url(proxy)
    return {"http": url, "https": url}


def _proxy_url(proxy: dict) -> str:
    host = str(proxy.get("proxyIp") or "").strip()
    port = proxy.get("proxyPort")
    if not host or not port:
        raise ProxyUnavailable("This cloud phone proxy is missing a host or port.")
    details = _proxy_details(proxy.get("proxyInfo"))
    scheme = str(details.get("type") or "http").strip().lower()
    if scheme in ("socks", "socks5"):
        scheme = "socks5h"
    elif scheme == "socks4":
        scheme = "socks4"
    elif scheme in ("https", "http"):
        scheme = "http"
    else:
        scheme = "http"
    user = str(details.get("username") or "")
    password = str(details.get("password") or "")
    auth = ""
    if user:
        auth = f"{quote(user, safe='')}:{quote(password, safe='')}@"
    return f"{scheme}://{auth}{host}:{int(port)}"


def _phone_proxy_key(phone_id: str) -> str:
    try:
        base, headers = api_headers()
        info = phone_info(base, headers, phone_id)
    except Exception as exc:
        raise ProxyUnavailable("Could not read the cloud phone proxy from MoreLogin.") from exc
    proxy = info.get("proxy") if isinstance(info.get("proxy"), dict) else {}
    return _key_from_proxy(proxy)


def _key_from_proxy(proxy: dict) -> str:
    host = str(proxy.get("proxyIp") or "").strip()
    port = str(proxy.get("proxyPort") or "").strip()
    details = _proxy_details(proxy.get("proxyInfo"))
    user = str(details.get("username") or "").strip()
    password = str(details.get("password") or "")
    if not host or not port or not user:
        return ""
    return f"{host}:{port}:{user}:{_session_id(password)}"


def _session_id(password: str) -> str:
    marker = "session-"
    if marker in password:
        return password.split(marker, 1)[1].split("_", 1)[0]
    import hashlib

    return hashlib.sha256(password.encode()).hexdigest()[:16]


def _next_working(used: dict) -> dict[str, str]:
    """Return the first unused proxy that accepts its login."""
    rejected = 0
    for choice in _unused_lines(used):
        if _proxy_accepts(choice):
            return choice
        rejected += 1
        if rejected >= 8:
            break
    if rejected:
        raise ProxyUnavailable("The unused proxies in proxy/proxies.txt were rejected.")
    raise ProxyUnavailable("No unused proxy left in proxy/proxies.txt.")


def _unused_lines(used: dict) -> list[dict[str, str]]:
    if not PROXY_LIST.is_file():
        raise ProxyUnavailable("proxy/proxies.txt is missing.")
    found: list[dict[str, str]] = []
    for line in PROXY_LIST.read_text(encoding="utf-8").splitlines():
        parsed = _parse_line(line)
        if parsed is None or parsed["key"] in used:
            continue
        found.append(parsed)
    return found


def _proxy_accepts(choice: dict[str, str]) -> bool:
    user = quote(choice["username"], safe="")
    password = quote(choice["password"], safe="")
    url = f"http://{user}:{password}@{choice['host']}:{choice['port']}"
    try:
        response = requests.get(
            "https://api.ipify.org",
            timeout=20,
            proxies={"http": url, "https": url},
        )
    except requests.RequestException:
        return False
    return response.status_code == 200 and bool(response.text.strip())


def _parse_line(line: str) -> dict[str, str] | None:
    text = line.strip()
    if not text or text.startswith("#") or "@" not in text or ":" not in text:
        return None
    creds, _, hostport = text.rpartition("@")
    user, _, password = creds.partition(":")
    host, _, port = hostport.rpartition(":")
    if not user or not password or not host or not port.isdigit():
        return None
    return {
        "username": user,
        "password": password,
        "host": host,
        "port": port,
        "key": f"{host}:{port}:{user}:{_session_id(password)}",
    }


def _set_proxy(phone_id: str, choice: dict[str, str]) -> None:
    try:
        base, headers = api_headers()
        result = requests.post(
            f"{base}/cloudphone/setProxy",
            headers=headers,
            json={
                "ids": [phone_id],
                "proxy": {
                    "proxyIp": choice["host"],
                    "proxyPort": int(choice["port"]),
                    "proxyProvider": 0,
                    "username": choice["username"],
                    "password": choice["password"],
                },
            },
            timeout=60,
        ).json()
    except requests.RequestException as exc:
        raise ProxyUnavailable("Could not update the cloud phone proxy.") from exc
    if result.get("code") != 0:
        raise ProxyUnavailable("MoreLogin refused the new cloud phone proxy.")
    info = phone_info(base, headers, phone_id)
    proxy = info.get("proxy") if isinstance(info.get("proxy"), dict) else {}
    if _key_from_proxy(proxy) != choice["key"]:
        raise ProxyUnavailable("The cloud phone proxy did not change.")


def _read_used() -> dict:
    if not USED_PATH.is_file():
        return {}
    try:
        data = json.loads(USED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    used = data.get("used") if isinstance(data, dict) else None
    return used if isinstance(used, dict) else {}


def _write_used(used: dict) -> None:
    USED_PATH.parent.mkdir(parents=True, exist_ok=True)
    USED_PATH.write_text(json.dumps({"used": used}, indent=2) + "\n", encoding="utf-8")


def _proxy_details(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}
