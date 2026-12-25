import json
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient

from fon_orchestrator.app import create_app
from fon_orchestrator.config import Settings
from test_api import TOKEN, command, start_message


class FakeASR:
    def __init__(self) -> None:
        self.ready = True
        self.started = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.ready = False

    async def transcribe(self, pcm: bytes) -> str:
        return "ваня, айос работает"


def test_websocket_transcript_and_local_exports(tmp_path) -> None:
    session_id = str(uuid4())
    backend = FakeASR()
    settings = Settings(auth_token=TOKEN, data_dir=tmp_path)
    speech = np.full(4000, 8000, dtype="<i2").tobytes()
    silence = np.zeros(4000, dtype="<i2").tobytes()

    with TestClient(create_app(settings, asr_backend=backend)) as client:
        health = client.get("/health").json()
        assert health["asr_ready"] is True
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            start = json.loads(start_message(session_id))
            start["payload"]["triggers"]["strong"] = []
            start["payload"]["triggers"]["domain"] = []
            socket.send_text(json.dumps(start))
            accepted = socket.receive_json()
            assert accepted["payload"]["asr_ready"] is True
            assert accepted["payload"]["asr_model"] == "ggml-large-v3-turbo.bin"

            for _ in range(4):
                socket.send_bytes(speech)
            assert socket.receive_json()["type"] == "session.stats"
            for _ in range(4):
                socket.send_bytes(silence)

            while True:
                event = socket.receive_json()
                if event["type"] == "transcript.final":
                    break
            assert event["payload"]["text"] == "Ваня, iOS работает"
            assert event["payload"]["start_ms"] == 0
            assert event["payload"]["end_ms"] == 1200

            socket.send_text(command("session.stop", session_id, {"reason": "test_done"}))
            assert socket.receive_json()["type"] == "session.ended"

    session_dir = tmp_path / "sessions" / session_id
    stored = [json.loads(line) for line in (session_dir / "transcript.jsonl").read_text().splitlines()]
    assert len(stored) == 1
    assert stored[0]["raw_text"] == "ваня, айос работает"
    assert "Ваня, iOS работает" in (session_dir / "transcript.txt").read_text()
    assert "[00:00:00] [unknown] Ваня, iOS работает" in (session_dir / "transcript.md").read_text()
    metadata = json.loads((session_dir / "session.json").read_text())
    assert metadata["transcript_segments"] == 1
    assert backend.started is True
