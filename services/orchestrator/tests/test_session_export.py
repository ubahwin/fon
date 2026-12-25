import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from fon_orchestrator.llm import MeetingState
from fon_orchestrator.models import SessionStartPayload
from fon_orchestrator.storage import SessionStorage
from test_api import start_message


def test_markdown_txt_and_jsonl_include_meeting_summary_and_topic_labels(tmp_path) -> None:
    session_id = str(uuid4())
    start = SessionStartPayload.model_validate(json.loads(start_message(session_id))["payload"])
    storage = SessionStorage(tmp_path, session_id, start, debug_audio=False, debug_limit_seconds=1)
    storage.append_transcript({
        "segment_id": "seg_1", "start_ms": 1000, "end_ms": 2500,
        "text": "Вань, проверь push на iOS", "raw_text": "ваня проверь пуш на айос",
        "revision": 2, "is_final": True,
    })
    storage.append_transcript({
        "segment_id": "seg_2", "start_ms": 3000, "end_ms": 5000,
        "text": "Договорились: сначала проверяем API", "raw_text": "исходный текст сохранён",
        "revision": 1, "is_final": True,
    })
    storage.append_event("meeting.state", {
        "meeting_summary": "Обсуждают доставку статусов в iOS-клиент.",
        "current_topic": "Push на iOS",
        "topic_key": "ios-push",
        "decisions": ["Сначала проверяем API."],
        "open_questions": ["Как клиент получает статус в фоне?"],
        "segment_topics": [
            {"segment_id": "seg_1", "topic": "iOS"},
            {"segment_id": "seg_2", "topic": "backend"},
            {"segment_id": "seg_2", "topic": "not-a-topic"},
        ],
    })

    session_dir = tmp_path / "sessions" / session_id
    markdown = (session_dir / "transcript.md").read_text(encoding="utf-8")
    assert markdown.startswith("# Тестовый созвон — ")
    assert "## Кратко\nОбсуждают доставку статусов в iOS-клиент." in markdown
    assert "## Решения\n- Сначала проверяем API." in markdown
    assert "## Открытые вопросы\n- Как клиент получает статус в фоне?" in markdown
    assert "[00:00:01] [iOS] Вань, проверь push на iOS" in markdown
    assert "[00:00:03] [backend] Договорились: сначала проверяем API" in markdown

    text = (session_dir / "transcript.txt").read_text(encoding="utf-8")
    assert "# Тестовый созвон" not in text
    assert "##" not in text
    assert "Кратко\nОбсуждают доставку статусов в iOS-клиент." in text
    assert "[00:00:01] [iOS] Вань, проверь push на iOS" in text

    stored = [json.loads(line) for line in (session_dir / "transcript.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [item["topic"] for item in stored] == ["iOS", "backend"]
    assert stored[0]["raw_text"] == "ваня проверь пуш на айос"
    assert stored[1]["raw_text"] == "исходный текст сохранён"
    assert "speaker_id" not in stored[0] or stored[0]["speaker_id"] is None


def test_meeting_state_accepts_only_known_topics() -> None:
    state = MeetingState.model_validate({
        "segment_topics": [{"segment_id": "seg_1", "topic": "design"}],
    })
    assert state.segment_topics[0].topic == "design"
    with pytest.raises(ValidationError):
        MeetingState.model_validate({
            "segment_topics": [{"segment_id": "seg_1", "topic": "CEO"}],
        })
