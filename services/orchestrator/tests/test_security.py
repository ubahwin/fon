import json
from uuid import uuid4

import pytest
from starlette.websockets import WebSocketDisconnect

from fon_orchestrator.config import Settings
from test_api import TOKEN, command, make_client, start_message


def test_session_delete_requires_token_removes_all_files_and_rejects_active(tmp_path) -> None:
    session_id = str(uuid4())
    with make_client(tmp_path) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            socket.send_text(start_message(session_id))
            assert socket.receive_json()["type"] == "session.accepted"
            url = f"/sessions/{session_id}"
            assert client.delete(url).status_code == 401
            assert client.delete(url, headers={"X-Fon-Token": "wrong"}).status_code == 401
            assert client.delete(url, headers={"X-Fon-Token": TOKEN}).status_code == 409
            socket.send_text(command("session.stop", session_id, {"reason": "test_done"}))
            assert socket.receive_json()["type"] == "session.ended"

        debug_dir = tmp_path / "debug"
        debug_dir.mkdir()
        debug_wav = debug_dir / f"{session_id}.wav"
        debug_wav.write_bytes(b"test")
        headers = {"X-Fon-Token": TOKEN}
        assert client.delete(f"/sessions/{session_id}", headers=headers).status_code == 204
        assert not (tmp_path / "sessions" / session_id).exists()
        assert not debug_wav.exists()
        assert client.delete(f"/sessions/{session_id}", headers=headers).status_code == 404


def test_websocket_rejects_non_extension_origin(tmp_path) -> None:
    with make_client(tmp_path) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                "/v1/session", headers={"origin": "https://example.com"}
            ):
                pass


def test_websocket_limits_text_and_binary_messages(tmp_path) -> None:
    with make_client(tmp_path) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            socket.send_text("x" * (64 * 1024 + 1))
            error = socket.receive_json()
            assert error["type"] == "session.error"
            assert error["payload"]["code"] == "BAD_MESSAGE"

    settings = Settings(auth_token=TOKEN, data_dir=tmp_path, max_binary_message_bytes=100)
    from fon_orchestrator.app import create_app
    from fastapi.testclient import TestClient

    with TestClient(create_app(settings)) as client:
        with client.websocket_connect(
            "/v1/session", headers={"origin": "chrome-extension://test"}
        ) as socket:
            start = json.loads(start_message(str(uuid4())))
            socket.send_text(json.dumps(start))
            assert socket.receive_json()["type"] == "session.accepted"
            socket.send_bytes(b"\x00" * 101)
            error = socket.receive_json()
            assert error["type"] == "session.error"
            assert error["payload"]["code"] == "BAD_MESSAGE"
