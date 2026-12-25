#!/usr/bin/env python3
"""Load development settings and run the orchestrator in the foreground."""

from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
if not ENV_PATH.exists() and (ROOT.parent / ".env").exists():
    ENV_PATH = ROOT.parent / ".env"

if ENV_PATH.exists():
    for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

from fon_orchestrator.__main__ import main

if __name__ == "__main__":
    main()
