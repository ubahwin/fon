import json
from uuid import uuid4

import numpy as np
from fastapi.testclient import TestClient

from fon_orchestrator.app import create_app
from fon_orchestrator.config import Settings
from fon_orchestrator.llm import AlertCard, MeetingState
from test_api import TOKEN, command, start_message


class FakeASR:
    ready = True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def transcribe(self, pcm: bytes) -> str:
        return "Вань, можешь подсказать, как работает фоновый режим iOS?"


class FakeLLM:
    ready = True

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def classify_episode(self, payload: dict) -> AlertCard:
        return self.result()

    async def build_alert(self, payload: dict) -> AlertCard:
        return self.result()

    async def update_meeting_state(self, payload: dict) -> MeetingState:
        return MeetingState()

    @staticmethod
    def result() -> AlertCard:
        return AlertCard(
            kind="direct_question",
            state="ready",
            title="Вопрос про фоновый режим iOS",
            meeting_context="Обсуждают iOS-клиента.",
            recent_context="Говорят о фоновом режиме.",
            question="Как работает фоновый режим iOS?",
            suggested_clarifications=[],
        )


def test_websocket_propagates_llm_summary_and_keeps_fallback_contract(tmp_path) -> None:
    session_id = str(uuid4())
    speech = np.full(4000, 8000, dtype="<i2").tobytes()
    silence = np.zeros(4000, dtype="<i2").tobytes()

    with TestClient(create_app(
        Settings(auth_token=TOKEN, data_dir=tmp_path),
        asr_backend=FakeASR(),
        llm_backend=FakeLLM(),
    )) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            start = json.loads(start_message(session_id))
            start["payload"]["triggers"]["strong"] = ["Вань"]
            socket.send_text(json.dumps(start))
            accepted = socket.receive_json()
            assert accepted["payload"]["llm_ready"] is True

            for _ in range(4):
                socket.send_bytes(speech)
            assert socket.receive_json()["type"] == "session.stats"
            for _ in range(4):
                socket.send_bytes(silence)

            summarized = None
            for _ in range(20):
                event = socket.receive_json()
                if event["type"] == "alert.update" and event["payload"]["summary_available"]:
                    summarized = event["payload"]
                    break
            assert summarized is not None
            assert summarized["title"] == "Вопрос про фоновый режим iOS"
            assert summarized["question"] == "Как работает фоновый режим iOS?"
            assert summarized["fallback_note"] == ""

            socket.send_text(command("session.stop", session_id, {"reason": "test_done"}))
            final = None
            for _ in range(20):
                event = socket.receive_json()
                if event["type"] == "alert.final":
                    final = event["payload"]
                if event["type"] == "session.ended":
                    break
            assert final is not None
            assert final["summary_available"] is True
