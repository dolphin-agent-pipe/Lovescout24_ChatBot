#!/usr/bin/env python3
"""Backward-compatible entry point — use scripts/extract_auth_token.py."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = "lovescout24"


def main() -> int:
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "extract_auth_token.py"),
        DEFAULT_PROFILE,
    ]
    return subprocess.call(cmd, cwd=str(ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
