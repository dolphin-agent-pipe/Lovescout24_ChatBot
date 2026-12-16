#!/usr/bin/env python3
"""Upload local images to a MoreLogin cloud phone gallery (DCIM/Camera)."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import requests

from morelogin_openapi import api_headers as _ml_api_headers, resolve_profile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = "lovescout24"
DEFAULT_DEST = "/sdcard/DCIM/Camera"
SEED_DIR = ROOT / "scripts" / "seed_photos"
PROFILE_PHOTOS_DIR = ROOT / "profile_photos"


def load_env() -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"')
    return out


def api_headers() -> tuple[str, dict]:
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


def exe(base: str, h: dict, phone_id: str, command: str) -> str:
    j = requests.post(
        f"{base}/cloudphone/exeCommand",
        headers=h,
        json={"id": phone_id, "command": command},
        timeout=120,
    ).json()
    if j.get("code") != 0:
        raise RuntimeError(j)
    return (j.get("data") or "").strip()


def upload_one(
    base: str,
    h: dict,
    phone_id: str,
    local: Path,
    dest_dir: str,
    *,
    dest_name: str | None = None,
) -> None:
    dest_name = dest_name or local.name
    r = requests.post(
        f"{base}/cloudphone/uploadUrl",
        headers=h,
        json={"id": phone_id, "fileName": dest_name},
        timeout=60,
    ).json()
    if r.get("code") != 0:
        raise RuntimeError(f"uploadUrl: {r}")
    presigned = r["data"]["presignedUrl"]
    put_url = presigned.split("?")[0]
    print(f"  PUT {local.name} ({local.stat().st_size} bytes)")
    with local.open("rb") as f:
        pr = requests.put(presigned, data=f, timeout=900)
        pr.raise_for_status()
    reg = requests.post(
        f"{base}/cloudphone/uploadFile",
        headers=h,
        json={
            "id": phone_id,
            "url": put_url,
            "uploadDest": dest_dir,
            "uploadType": 1,
        },
        timeout=60,
    ).json()
    if reg.get("code") != 0:
        raise RuntimeError(f"uploadFile: {reg}")
    file_id = reg["data"]["fileId"]
    deadline = time.time() + 600
    while time.time() < deadline:
        st = requests.post(
            f"{base}/cloudphone/uploadFileResult",
            headers=h,
            json={"id": phone_id, "fileId": file_id},
            timeout=60,
        ).json()
        status = (st.get("data") or {}).get("status")
        if status == 1:
            print(f"  delivered {dest_name}")
            return
        if status == 2:
            raise RuntimeError(f"upload failed: {st}")
        time.sleep(2)
    raise TimeoutError(f"timeout waiting for {dest_name}")


def is_under_profile_photos(path: Path) -> bool:
    try:
        path.resolve().relative_to(PROFILE_PHOTOS_DIR.resolve())
        return True
    except ValueError:
        return False


def media_scan(base: str, h: dict, phone_id: str, dest_dir: str) -> None:
    exe(
        base,
        h,
        phone_id,
        f"am broadcast -a android.intent.action.MEDIA_MOUNTED -d file://{dest_dir} 2>/dev/null; "
        "am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file:///sdcard/DCIM 2>/dev/null; true",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload photos to MoreLogin cloud phone")
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--dest", default=DEFAULT_DEST)
    parser.add_argument(
        "--files",
        nargs="*",
        help="Image paths (default: scripts/seed_photos/*.jpg, max 4)",
    )
    parser.add_argument(
        "--delete-after",
        action="store_true",
        help="Remove local source files after each successful upload",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Never delete local sources (overrides default for profile_photos)",
    )
    args = parser.parse_args()

    files = [Path(p) for p in args.files] if args.files else sorted(SEED_DIR.glob("*.jpg"))
    files = files[:4]
    if len(files) < 2:
        print("Need at least 2 image files", file=sys.stderr)
        return 2
    for p in files:
        if not p.is_file():
            print(f"missing file: {p}", file=sys.stderr)
            return 2

    base, h = api_headers()
    phone_id = resolve_profile(base, h, args.profile)
    info = requests.post(
        f"{base}/cloudphone/info",
        headers=h,
        json={"id": phone_id},
        timeout=60,
    ).json()
    data = info.get("data") or {}
    print(
        f"profile {args.profile} phone {phone_id} name={data.get('envName')} "
        f"status={data.get('envStatus')} remark={data.get('envRemark')}"
    )
    if data.get("envStatus") != 4:
        print("Warning: phone not powered on (envStatus!=4); upload may fail", file=sys.stderr)

    delete_after = args.delete_after or (
        not args.keep and all(is_under_profile_photos(p) for p in files)
    )

    print(f"Uploading {len(files)} photos to {args.dest} …")
    for i, local in enumerate(files, 1):
        source = local.resolve()
        # unique names on device
        upload_name = f"lovescout_profile_{i}{local.suffix.lower()}"
        staging = ROOT / "scripts" / f".upload_staging_{upload_name}"
        staging.write_bytes(local.read_bytes())
        try:
            upload_one(
                base, h, phone_id, staging, args.dest, dest_name=upload_name
            )
            if delete_after and source.is_file():
                source.unlink()
                print(f"  removed {source.relative_to(ROOT)}")
        finally:
            staging.unlink(missing_ok=True)

    print("Triggering media scan …")
    media_scan(base, h, phone_id, args.dest)
    listing = exe(base, h, phone_id, f"ls -la {args.dest} | tail -10")
    print("DCIM listing (tail):\n", listing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())