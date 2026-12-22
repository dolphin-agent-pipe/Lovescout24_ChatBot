"""One blacklist shared by every profile.

Likes must not be sent to an id on this list; they get a dislike instead.
A person is added when a message to them starts. Membership is read from
the shared database, with a small local copy of ids this app has added.
"""
from __future__ import annotations

import json
import threading

import pymysql

from lovescout.paths import DATA, ROOT

TABLES = ("lovoo_blacklist", "lovoo_blacklist_direkt")
_LOCAL = DATA / "blacklist.json"
_lock = threading.RLock()
_local = threading.local()
_known: set[str] = set()


class BlacklistUnavailable(RuntimeError):
    """The shared blacklist could not be read."""


def contains(user_id: str) -> bool:
    uid = str(user_id or "").strip()
    if not uid:
        return False
    if uid in _read_local() or uid in _known:
        return True
    hits = [_exists(table, uid) for table in _tables()]
    if any(hit is None for hit in hits):
        raise BlacklistUnavailable("Could not read the blacklist.")
    listed = any(hits)
    if listed:
        with _lock:
            _known.add(uid)
    return listed


def add(user_id: str, added_by: str = "") -> bool:
    """Add one id. Returns True when at least one shared table accepted it."""
    uid = str(user_id or "").strip()
    if not uid:
        return False
    remote_ok = False
    for table in _tables():
        if _insert(table, uid, added_by):
            remote_ok = True
    with _lock:
        _known.add(uid)
        local = _read_local()
        local.add(uid)
        _write_local(local)
    return remote_ok


def _tables() -> tuple[str, ...]:
    raw = _env().get("BLACKLIST_TABLES", "")
    names = tuple(part.strip() for part in raw.split(",") if part.strip())
    return names or TABLES


def _env() -> dict[str, str]:
    path = ROOT / ".env"
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"')
    return out


def _connect():
    env = _env()
    host = env.get("BLACKLIST_DB_HOST", "")
    user = env.get("BLACKLIST_DB_USER", "")
    password = env.get("BLACKLIST_DB_PASS", "")
    database = env.get("BLACKLIST_DB_NAME", "")
    if not (host and user and database):
        return None
    try:
        port = int(env.get("BLACKLIST_DB_PORT") or "3306")
    except ValueError:
        port = 3306
    try:
        return pymysql.connect(
            host=host,
            user=user,
            password=password,
            database=database,
            port=port,
            charset="utf8mb4",
            connect_timeout=10,
            read_timeout=20,
            write_timeout=20,
            autocommit=True,
        )
    except Exception:
        return None


def _connection():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:
            _close_thread_conn()
    conn = _connect()
    _local.conn = conn
    return conn


def _close_thread_conn() -> None:
    conn = getattr(_local, "conn", None)
    _local.conn = None
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        pass


def _exists(table: str, user_id: str) -> bool | None:
    if not _safe_table(table):
        return None
    conn = _connection()
    if conn is None:
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT 1 FROM {table} WHERE user_id = %s LIMIT 1", (user_id,))
            return cur.fetchone() is not None
    except Exception:
        _close_thread_conn()
        return None


def _insert(table: str, user_id: str, added_by: str) -> bool:
    if not _safe_table(table):
        return False
    conn = _connection()
    if conn is None:
        return False
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"INSERT IGNORE INTO {table} (user_id, added_by_email) VALUES (%s, %s)",
                (user_id, added_by or ""),
            )
        return True
    except Exception:
        _close_thread_conn()
        return False


def _safe_table(name: str) -> bool:
    return bool(name) and all(ch.isalnum() or ch == "_" for ch in name)


def _read_local() -> set[str]:
    if not _LOCAL.is_file():
        return set()
    try:
        raw = json.loads(_LOCAL.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    values = raw.get("ids") if isinstance(raw, dict) else None
    if not isinstance(values, list):
        return set()
    return {str(item).strip() for item in values if str(item).strip()}


def _write_local(values: set[str]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"ids": sorted(values)}, ensure_ascii=False)
    tmp = _LOCAL.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(_LOCAL)
