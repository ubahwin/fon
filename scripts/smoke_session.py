#!/usr/bin/env python3
"""Exercise a real running local service with one second of synthetic PCM audio."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from uuid import uuid4

import numpy as np
import websockets

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists() and (ROOT.parent / ".env").exists():
        env_path = ROOT.parent / ".env"
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def event(event_type: str, session_id: str, payload: dict) -> str:
    return json.dumps(
        {
            "v": 1,
            "type": event_type,
            "session_id": session_id,
            "event_id": str(uuid4()),
            "ts": datetime.now(timezone.utc).isoformat(),
            "payload": payload,
        }
    )


async def main() -> None:
    load_env()
    session_id = str(uuid4())
    uri = f"ws://{os.getenv('FON_HOST', '127.0.0.1')}:{os.getenv('FON_PORT', '8765')}/v1/session"
    start_payload = {
        "auth_token": os.environ["FON_AUTH_TOKEN"],
        "tab": {"title": "Synthetic smoke test", "service_hint": "generic_browser_call"},
        "locale": "ru",
        "audio": {
            "encoding": "pcm_s16le",
            "sample_rate": 16000,
            "channels": 1,
            "chunk_ms": 250,
        },
        "triggers": {
            "strong": ["Ваня"],
            "domain": ["iOS"],
            "strong_cooldown_sec": 10,
            "domain_cooldown_sec": 60,
            "episode_default_sec": 12,
            "episode_hard_cap_sec": 20,
        },
        "retention": {"save_transcript": False, "save_audio": False},
    }

    async with websockets.connect(
        uri,
        origin="chrome-extension://smoke-test",
        ping_interval=None,
    ) as socket:
        await socket.send(event("session.start", session_id, start_payload))
        accepted = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
        assert accepted["type"] == "session.accepted", accepted

        time = np.arange(4000, dtype=np.float32) / 16000
        samples = (np.sin(2 * np.pi * 440 * time) * 8000).astype("<i2").tobytes()
        for _ in range(4):
            await socket.send(samples)

        stats = json.loads(await asyncio.wait_for(socket.recv(), timeout=3))
        assert stats["type"] == "session.stats", stats
        assert stats["payload"]["audio_duration_ms"] == 1000, stats
        assert stats["payload"]["bytes_received"] == 32000, stats

        await socket.send(event("session.stop", session_id, {"reason": "smoke_test"}))
        while True:
            message = json.loads(await asyncio.wait_for(socket.recv(), timeout=30))
            if message["type"] == "transcript.final":
                print(f"Transcript: {message['payload']['text']}")
            if message["type"] == "session.ended":
                ended = message
                break

    print("Smoke OK: accepted → 32000 PCM bytes → 1000 ms → clean stop")


if __name__ == "__main__":
    asyncio.run(main())
