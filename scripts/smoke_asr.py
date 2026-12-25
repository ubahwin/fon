#!/usr/bin/env python3
"""Send a 16 kHz mono WAV through the real session and print transcript events."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
from uuid import uuid4
import wave

import websockets

from smoke_session import event, load_env


async def main() -> None:
    load_env()
    if len(sys.argv) != 2:
        raise SystemExit("Использование: .venv/bin/python scripts/smoke_asr.py path/to/speech.wav")
    path = Path(sys.argv[1])
    with wave.open(str(path), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2 or source.getframerate() != 16000:
            raise SystemExit("Нужен WAV: 16 кГц, mono, PCM16")
        pcm = source.readframes(source.getnframes())
    pcm += bytes(16000 * 2)  # One second of silence closes the final phrase.

    session_id = str(uuid4())
    uri = f"ws://{os.getenv('FON_HOST', '127.0.0.1')}:{os.getenv('FON_PORT', '8765')}/v1/session"
    payload = {
        "auth_token": os.environ["FON_AUTH_TOKEN"],
        "tab": {"title": f"ASR smoke: {path.name}", "service_hint": "generic_browser_call"},
        "locale": "ru",
        "audio": {"encoding": "pcm_s16le", "sample_rate": 16000, "channels": 1, "chunk_ms": 250},
        "triggers": {
            "strong": ["Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин"], "domain": ["iOS", "айос", "ай оэс"],
            "strong_cooldown_sec": 10, "domain_cooldown_sec": 60,
            "episode_default_sec": 12, "episode_hard_cap_sec": 20,
        },
        "retention": {"save_transcript": True, "save_audio": False},
    }

    finals = []
    async with websockets.connect(uri, origin="chrome-extension://smoke-test", ping_interval=None) as socket:
        await socket.send(event("session.start", session_id, payload))
        accepted = json.loads(await socket.recv())
        assert accepted["type"] == "session.accepted", accepted
        assert accepted["payload"]["asr_ready"] is True, accepted
        for offset in range(0, len(pcm), 8000):
            await socket.send(pcm[offset:offset + 8000])
        await socket.send(event("session.stop", session_id, {"reason": "asr_smoke"}))

        while True:
            message = json.loads(await asyncio.wait_for(socket.recv(), timeout=45))
            if message["type"] in ("transcript.partial", "transcript.final"):
                item = message["payload"]
                print(f"{message['type']} [{item['start_ms']}–{item['end_ms']} ms]: {item['text']}")
                if message["type"] == "transcript.final":
                    finals.append(item["text"])
            elif message["type"] in ("alert.preview", "alert.update", "alert.final"):
                item = message["payload"]
                print(f"{message['type']}: {item['title']} · {item['body']}")
            elif message["type"] == "asr.status":
                print(f"ASR status: {message['payload']}")
            elif message["type"] == "session.ended":
                break

    assert finals, "Whisper не вернул ни одного финального сегмента"
    print(f"ASR smoke OK: {len(finals)} final segment(s), session {session_id}")


if __name__ == "__main__":
    asyncio.run(main())
