#!/usr/bin/env python3
"""Run a real-time PCM soak session and record service/model memory and ASR queue metrics."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
from uuid import uuid4
import wave

import numpy as np
import websockets

ROOT = Path(__file__).resolve().parents[1]
CHUNK_MS = 250
SAMPLE_RATE = 16000
SAMPLES_PER_CHUNK = SAMPLE_RATE * CHUNK_MS // 1000


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def event(event_type: str, session_id: str, payload: dict) -> str:
    return json.dumps({
        "v": 1,
        "type": event_type,
        "session_id": session_id,
        "event_id": str(uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    })


def start_payload() -> dict:
    return {
        "auth_token": os.environ["FON_AUTH_TOKEN"],
        "tab": {"title": "Fon soak test", "service_hint": "generic_browser_call"},
        "locale": "ru",
        "audio": {
            "encoding": "pcm_s16le", "sample_rate": SAMPLE_RATE,
            "channels": 1, "chunk_ms": CHUNK_MS,
        },
        "triggers": {
            "strong": ["Ваня"], "domain": ["iOS"],
            "strong_cooldown_sec": 10, "domain_cooldown_sec": 60,
            "episode_default_sec": 12, "episode_hard_cap_sec": 20,
        },
        "retention": {"save_transcript": False, "save_audio": False},
    }


def tone_chunk() -> bytes:
    time = np.arange(SAMPLES_PER_CHUNK, dtype=np.float32) / SAMPLE_RATE
    return (np.sin(2 * np.pi * 440 * time) * 8000).astype("<i2").tobytes()


def wav_chunks(path: Path) -> list[bytes]:
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError("WAV должен быть mono, PCM16, 16000 Гц")
        frames = source.readframes(source.getnframes())
    chunks = [frames[index:index + SAMPLES_PER_CHUNK * 2] for index in range(0, len(frames), SAMPLES_PER_CHUNK * 2)]
    chunks = [chunk for chunk in chunks if len(chunk) == SAMPLES_PER_CHUNK * 2]
    if not chunks:
        raise ValueError("WAV слишком короткий")
    return chunks


def memory_snapshot() -> dict:
    output = subprocess.check_output(["ps", "-axo", "pid=,rss=,command="], text=True)
    processes = []
    for line in output.splitlines():
        if not any(name in line for name in ("whisper-server", "llama-server", "scripts/run_service.py")):
            continue
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            processes.append({"pid": int(parts[0]), "rss_mib": round(int(parts[1]) / 1024, 1)})
    return {"processes": processes, "total_rss_mib": round(sum(item["rss_mib"] for item in processes), 1)}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration-sec", type=int, default=2700, help="Реальная длительность, по умолчанию 45 минут")
    parser.add_argument("--wav", type=Path, help="Необязательный mono PCM16 WAV 16 кГц для нагрузки ASR")
    args = parser.parse_args()
    if args.duration_sec < 1:
        raise SystemExit("duration-sec должен быть положительным")
    load_env()
    chunks = wav_chunks(args.wav) if args.wav else [tone_chunk()]
    session_id = str(uuid4())
    uri = f"ws://{os.getenv('FON_HOST', '127.0.0.1')}:{os.getenv('FON_PORT', '8765')}/v1/session"
    report_dir = ROOT / "data" / "logs"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"soak-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.jsonl"
    latest_stats: dict = {}
    transcript_segments = 0
    ended = asyncio.Event()

    async def receive(socket) -> None:
        nonlocal latest_stats, transcript_segments
        async for raw in socket:
            message = json.loads(raw)
            if message["type"] == "session.stats":
                latest_stats = message["payload"]
            elif message["type"] == "transcript.final":
                transcript_segments += 1
            elif message["type"] == "session.ended":
                ended.set()
            elif message["type"] == "session.error":
                raise RuntimeError(str(message["payload"]))

    with report_path.open("w", encoding="utf-8") as report:
        def write_report(kind: str, elapsed: float) -> None:
            row = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "type": kind,
                "elapsed_sec": round(elapsed, 2),
                "stats": latest_stats,
                "transcript_segments": transcript_segments,
                "memory": memory_snapshot(),
            }
            report.write(json.dumps(row, ensure_ascii=False) + "\n")
            report.flush()

        loop = asyncio.get_running_loop()
        started = loop.time()
        async with websockets.connect(uri, origin="chrome-extension://soak-test", ping_interval=None) as socket:
            await socket.send(event("session.start", session_id, start_payload()))
            accepted = json.loads(await asyncio.wait_for(socket.recv(), timeout=10))
            if accepted["type"] != "session.accepted":
                raise RuntimeError(str(accepted))
            receiver = asyncio.create_task(receive(socket))
            write_report("started", 0)
            total_frames = args.duration_sec * 1000 // CHUNK_MS
            try:
                for index in range(total_frames):
                    await socket.send(chunks[index % len(chunks)])
                    elapsed = loop.time() - started
                    if index % 40 == 0:
                        write_report("progress", elapsed)
                        print(
                            f"{elapsed:.0f}/{args.duration_sec} с · "
                            f"ASR queue={latest_stats.get('asr_queue_size', 0)} · "
                            f"фраз={transcript_segments} · RSS={memory_snapshot()['total_rss_mib']} МиБ",
                            flush=True,
                        )
                    target = started + (index + 1) * CHUNK_MS / 1000
                    await asyncio.sleep(max(0, target - loop.time()))
                await socket.send(event("session.stop", session_id, {"reason": "soak_complete"}))
                await asyncio.wait_for(ended.wait(), timeout=60)
            finally:
                if not ended.is_set():
                    await socket.send(event("session.stop", session_id, {"reason": "soak_interrupted"}))
                await asyncio.wait_for(receiver, timeout=60)
            write_report("finished", loop.time() - started)

    print(f"Soak OK: {args.duration_sec} с, фраз={transcript_segments}. Отчёт: {report_path}")


if __name__ == "__main__":
    asyncio.run(main())
