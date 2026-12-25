from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from fon_orchestrator.app import create_app
from fon_orchestrator.config import Settings


TOKEN = "test-local-token-123456"


def start_message(session_id: str, token: str = TOKEN) -> str:
    return json.dumps(
        {
            "v": 1,
            "type": "session.start",
            "session_id": session_id,
            "event_id": "start-1",
            "ts": datetime.now(timezone.utc).isoformat(),
            "payload": {
                "auth_token": token,
                "tab": {"title": "Тестовый созвон", "service_hint": "generic_browser_call"},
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
                "retention": {"save_transcript": True, "save_audio": False},
            },
        }
    )


def command(event_type: str, session_id: str, payload: dict | None = None) -> str:
    return json.dumps(
        {
            "v": 1,
            "type": event_type,
            "session_id": session_id,
            "event_id": str(uuid4()),
            "ts": datetime.now(timezone.utc).isoformat(),
            "payload": payload or {},
        }
    )


def make_client(tmp_path: Path) -> TestClient:
    settings = Settings(auth_token=TOKEN, data_dir=tmp_path)
    return TestClient(create_app(settings))


def test_health_does_not_expose_token_or_claim_models(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["asr_ready"] is False
    assert body["llm_ready"] is False
    assert TOKEN not in response.text


def test_pcm_session_round_trip_and_local_metadata(tmp_path: Path, caplog) -> None:
    session_id = str(uuid4())
    with caplog.at_level(logging.INFO, logger="fon.orchestrator"):
        with make_client(tmp_path) as client:
            with client.websocket_connect(
                "/v1/session", headers={"origin": "chrome-extension://test"}
            ) as socket:
                socket.send_text(start_message(session_id))
                accepted = socket.receive_json()
                assert accepted["type"] == "session.accepted"
                assert accepted["payload"]["audio_input_sample_rate"] == 16000

                for _ in range(4):
                    socket.send_bytes(b"\x01\x00" * 4000)
                stats = socket.receive_json()
                assert stats["type"] == "session.stats"
                assert stats["payload"]["audio_duration_ms"] == 1000
                assert stats["payload"]["bytes_received"] == 32000

                socket.send_text(command("session.stop", session_id, {"reason": "test_done"}))
                ended = socket.receive_json()
                assert ended["type"] == "session.ended"
                assert ended["payload"]["reason"] == "test_done"

    metadata = json.loads(
        (tmp_path / "sessions" / session_id / "session.json").read_text(encoding="utf-8")
    )
    assert metadata["end_reason"] == "test_done"
    assert "auth_token" not in metadata
    assert metadata["audio_stats"]["bytes_received"] == 32000
    assert "запущена (Тестовый созвон), вход 16000 Гц" in caplog.text
    assert "PCM кадров=4, длительность=1.00 с" in caplog.text
    assert "получено=31.2 КиБ, RMS=0.000031" in caplog.text
    assert "остановлена (test_done), кадров=4" in caplog.text


def test_wrong_token_is_rejected(tmp_path: Path) -> None:
    session_id = str(uuid4())
    with make_client(tmp_path) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            socket.send_text(start_message(session_id, token="wrong-token-123456789"))
            error = socket.receive_json()
    assert error["type"] == "session.error"
    assert error["payload"]["code"] == "AUTH_FAILED"
    assert not (tmp_path / "sessions" / session_id).exists()
