from uuid import uuid4

from fastapi.testclient import TestClient

from fon_orchestrator.app import create_app
from fon_orchestrator.config import Settings
from test_api import TOKEN


def test_transcript_export_requires_token_and_returns_markdown(tmp_path) -> None:
    session_id = uuid4()
    session_dir = tmp_path / "sessions" / str(session_id)
    session_dir.mkdir(parents=True)
    (session_dir / "transcript.md").write_text("# Созвон\n\n[00:00:01] Тест\n", encoding="utf-8")

    with TestClient(create_app(Settings(auth_token=TOKEN, data_dir=tmp_path))) as client:
        url = f"/sessions/{session_id}/transcript?format=md"
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"X-Fon-Token": "wrong"}).status_code == 401
        response = client.get(url, headers={"X-Fon-Token": TOKEN})
        assert response.status_code == 200
        assert response.text == "# Созвон\n\n[00:00:01] Тест\n"
        assert "attachment" in response.headers["content-disposition"]
        assert client.get(
            f"/sessions/{uuid4()}/transcript?format=md", headers={"X-Fon-Token": TOKEN}
        ).status_code == 404
        assert client.get(
            url.replace("format=md", "format=exe"), headers={"X-Fon-Token": TOKEN}
        ).status_code == 400
