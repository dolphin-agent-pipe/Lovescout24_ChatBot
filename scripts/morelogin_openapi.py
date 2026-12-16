"""MoreLogin cloud Open API helpers (.env credentials)."""
from __future__ import annotations

import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
ENV_STATUS_ON = 4
ENV_STATUS_OFF = 2
ENV_STATUS_STARTING = 3
BOOT_POLL_SEC = 10
BOOT_TIMEOUT_SEC = 600


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def api_headers() -> tuple[str, dict[str, str]]:
    env = load_env()
    base = env["MORELOGIN_API_ADDRESS"].rstrip("/")
    r = requests.post(
        f"{base}/oauth2/token",
        json={
            "client_id": env["MORELOGIN_APP_ID"],
            "client_secret": env["MORELOGIN_API_KEY"],
            "grant_type": "client_credentials",
        },
        timeout=60,
    ).json()
    if r.get("code") != 0:
        raise RuntimeError(f"oauth failed: {r}")
    return base, {"Authorization": "Bearer " + r["data"]["access_token"]}


def resolve_profile(base: str, h: dict[str, str], profile: str) -> str:
    """Map MoreLogin profile name (envName) to cloud phone id; numeric id still accepted."""
    profile = profile.strip()
    if profile.isdigit():
        return profile
    needle = profile.lower()
    page_no = 1
    while page_no <= 20:
        page = requests.post(
            f"{base}/cloudphone/page",
            headers=h,
            json={"pageNo": page_no, "pageSize": 50},
            timeout=60,
        ).json()
        data = page.get("data") or {}
        for row in data.get("dataList") or []:
            name = (row.get("envName") or "").lower()
            if name == needle:
                return str(row["id"])
        for row in data.get("dataList") or []:
            name = (row.get("envName") or "").lower()
            if needle in name:
                return str(row["id"])
        pages = int(data.get("pages") or 1)
        if page_no >= pages:
            break
        page_no += 1
    raise RuntimeError(f"no cloud phone profile matches {profile!r}")


def resolve_phone_ref(base: str, h: dict[str, str], ref: str) -> str:
    return resolve_profile(base, h, ref)


def phone_info(base: str, h: dict[str, str], phone_id: str) -> dict:
    j = requests.post(
        f"{base}/cloudphone/info",
        headers=h,
        json={"id": phone_id},
        timeout=60,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(j)
    return j.get("data") or {}


def exe_command(base: str, h: dict[str, str], phone_id: str, command: str) -> tuple[int, str]:
    """Return (api_code, stdout). api_code 0 means shell ran."""
    j = requests.post(
        f"{base}/cloudphone/exeCommand",
        headers=h,
        json={"id": phone_id, "command": command},
        timeout=300,
    ).json()
    return int(j.get("code", -1)), (j.get("data") or "").strip()


def phone_shell_ready(base: str, h: dict[str, str], phone_id: str) -> bool:
    code, out = exe_command(base, h, phone_id, "getprop sys.boot_completed")
    return code == 0 and out == "1"


def power_on(base: str, h: dict[str, str], phone_id: str) -> None:
    j = requests.post(
        f"{base}/cloudphone/powerOn",
        headers=h,
        json={"id": phone_id},
        timeout=120,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(f"powerOn failed: {j}")


def power_off(base: str, h: dict[str, str], phone_id: str) -> None:
    j = requests.post(
        f"{base}/cloudphone/powerOff",
        headers=h,
        json={"id": phone_id},
        timeout=120,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(f"powerOff failed: {j}")


def ensure_phone_ready(
    base: str,
    h: dict[str, str],
    phone_id: str,
    *,
    allow_power_on: bool = True,
    log=print,
) -> dict:
    """Power on if needed and wait until envStatus=4 and Android boot completed."""
    info = phone_info(base, h, phone_id)
    status = info.get("envStatus")
    log(
        f"phone {phone_id} name={info.get('envName')!r} envStatus={status} "
        f"remark={info.get('envRemark')!r}"
    )
    if status != ENV_STATUS_ON:
        if not allow_power_on:
            name = info.get("envName") or phone_id
            raise RuntimeError(
                f"profile {name!r} is not running (envStatus={status}, "
                f"4=on). Drop --no-power-on to power on automatically, e.g.\n"
                f"  python scripts/extract_auth_token.py {name}"
            )
        if status == ENV_STATUS_OFF:
            log("starting cloud phone (POST /cloudphone/powerOn)…")
            power_on(base, h, phone_id)
        elif status == ENV_STATUS_STARTING:
            log("cloud phone is booting (envStatus=3)…")
        else:
            log(f"envStatus={status}; trying powerOn…")
            power_on(base, h, phone_id)
    deadline = time.time() + BOOT_TIMEOUT_SEC
    while time.time() < deadline:
        info = phone_info(base, h, phone_id)
        status = info.get("envStatus")
        if status == ENV_STATUS_ON and phone_shell_ready(base, h, phone_id):
            log("cloud phone ready (boot completed)")
            return info
        log(f"waiting for boot… envStatus={status}")
        time.sleep(BOOT_POLL_SEC)
    raise TimeoutError(f"phone {phone_id} not ready within {BOOT_TIMEOUT_SEC}s")