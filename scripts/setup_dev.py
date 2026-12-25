#!/usr/bin/env python3
"""Create a local development token without overwriting existing settings."""

from pathlib import Path
import secrets

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"

if ENV_PATH.exists():
    print("Существующий .env сохранён без изменений.")
else:
    token = secrets.token_urlsafe(32)
    ENV_PATH.write_text(
        "FON_HOST=127.0.0.1\n"
        "FON_PORT=8765\n"
        f"FON_AUTH_TOKEN={token}\n"
        "FON_DATA_DIR=data\n"
        "FON_DEBUG_AUDIO=0\n"
        "FON_DEBUG_AUDIO_LIMIT_SEC=60\n",
        encoding="utf-8",
    )
    try:
        ENV_PATH.chmod(0o600)
    except OSError:
        pass
    print("Создан .env с новым локальным токеном.")

print("Токен будет встроен только в локальную сборку расширения.")
