import json
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient

from fon_orchestrator.app import create_app
from fon_orchestrator.config import Settings
from test_api import TOKEN, command, start_message


class FakeASR:
    ready = True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def transcribe(self, pcm: bytes) -> str:
        return "Вань, можешь подсказать, почему это работает?"


def test_live_transcript_creates_alert_and_accepts_extend(tmp_path) -> None:
    session_id = str(uuid4())
    speech = np.full(4000, 8000, dtype="<i2").tobytes()
    silence = np.zeros(4000, dtype="<i2").tobytes()

    with TestClient(create_app(Settings(auth_token=TOKEN, data_dir=tmp_path), asr_backend=FakeASR())) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            start = json.loads(start_message(session_id))
            start["payload"]["triggers"]["strong"] = ["Ваня", "Вань"]
            socket.send_text(json.dumps(start))
            assert socket.receive_json()["type"] == "session.accepted"
            for _ in range(4):
                socket.send_bytes(speech)
            assert socket.receive_json()["type"] == "session.stats"
            for _ in range(4):
                socket.send_bytes(silence)

            preview = None
            for _ in range(20):
                event = socket.receive_json()
                if event["type"] == "alert.preview":
                    preview = event
                    break
            assert preview is not None, "alert.preview не получен за 20 событий"
            assert preview["payload"]["title"] == "Вас упомянули: Вань"
            assert preview["payload"]["question"] is not None
            episode_id = preview["payload"]["episode_id"]

            socket.send_text(command("episode.extend", session_id, {"episode_id": episode_id}))
            for _ in range(20):
                event = socket.receive_json()
                if event["type"] == "episode.ack":
                    assert event["payload"]["ok"] is True
                    break
            else:
                raise AssertionError("episode.ack не получен за 20 событий")

            socket.send_text(command("session.stop", session_id, {"reason": "test_done"}))
            final = None
            for _ in range(20):
                event = socket.receive_json()
                if event["type"] == "alert.final":
                    final = event
                if event["type"] == "session.ended":
                    break
            else:
                raise AssertionError("session.ended не получен за 20 событий")
            assert final is not None
            assert final["payload"]["episode_id"] == episode_id
            assert final["payload"]["summary_available"] is False
            assert "Вань, можешь подсказать" in final["payload"]["body"]

    events_path = tmp_path / "sessions" / session_id / "events.jsonl"
    history = [json.loads(line) for line in events_path.read_text().splitlines()]
    assert any(item["type"] == "trigger.detected" for item in history)
    assert any(item["type"] == "alert.preview" for item in history)
    assert any(item["type"] == "alert.final" for item in history)
    assert any(
        item["type"] == "episode.command"
        and item["payload"]["command"] == "episode.extend"
        and item["payload"]["ok"] is True
        for item in history
    )
