import asyncio

from fon_orchestrator.episodes import EpisodeManager
from fon_orchestrator.models import TriggerConfig
from fon_orchestrator.triggers import find_trigger_details


def segment(segment_id: str, text: str, revision: int = 1, end_ms: int = 2000) -> dict:
    return {
        "segment_id": segment_id,
        "text": text,
        "start_ms": end_ms - 1000,
        "end_ms": end_ms,
        "revision": revision,
    }


def test_locates_actual_vocative_and_approximate_audio_time() -> None:
    result = find_trigger_details("Ну, Вань, можешь подсказать?", ["Ваня", "Вань"], ["iOS"])
    assert result is not None
    assert result["kind"] == "strong"
    assert result["matched_text"] == "Вань"
    assert result["match_start"] > 0


def test_strong_episode_preview_context_final_and_cooldown() -> None:
    events = []
    stored = []

    async def emit(kind, payload):
        events.append((kind, payload))

    async def scenario() -> None:
        manager = EpisodeManager(TriggerConfig(), emit, lambda kind, payload: stored.append((kind, payload)))
        await manager.on_transcript(segment("seg_0", "Обсуждаем метрики", end_ms=80000), True)
        await manager.on_transcript(segment("seg_1", "Вань, можешь подсказать?", end_ms=86000), False)
        assert events[0][0] == "alert.preview"
        assert events[0][1]["sound"] is True
        assert events[0][1]["trigger"]["audio_time_ms"] == 85000
        assert "Обсуждаем метрики" in events[0][1]["body"]

        episode_id = events[0][1]["episode_id"]
        await manager.on_transcript(segment("seg_1", "Вань, можешь подсказать, почему?", 2, 86000), True)
        await manager.on_transcript(segment("seg_2", "Вань, повтор не нужен", end_ms=88000), False)
        assert sum(kind == "alert.preview" for kind, _ in events) == 1
        assert sum(kind == "alert.update" for kind, _ in events) == 0

        assert await manager.extend(episode_id) is True
        assert await manager.finalize(episode_id) is True
        final = [payload for kind, payload in events if kind == "alert.final"][-1]
        assert final["state"] == "ready"
        assert final["summary_available"] is False
        assert final["can_extend"] is False
        assert final["remaining_ms"] == 0
        assert final["question"] == "Вань, можешь подсказать, почему?"
        assert final["source_range"]["end_ms"] == 88000

        await manager.on_transcript(segment("seg_3", "Вань, это cooldown", end_ms=90000), True)
        assert sum(kind == "alert.preview" for kind, _ in events) == 1
        assert any(kind == "trigger.suppressed" for kind, _ in stored)
        await manager.close_all()

    asyncio.run(scenario())


def test_domain_is_silent_until_final_and_dismiss_closes_card() -> None:
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    async def scenario() -> None:
        manager = EpisodeManager(TriggerConfig(), emit, lambda kind, payload: None)
        await manager.on_transcript(segment("seg_1", "Поговорим про iOS"), False)
        assert events == []
        await manager.on_transcript(segment("seg_1", "Поговорим про iOS и API", 2), True)
        assert events[0][0] == "alert.preview"
        assert events[0][1]["sound"] is False
        episode_id = events[0][1]["episode_id"]
        assert await manager.dismiss(episode_id) is True
        assert events[-1][0] == "episode.closed"
        await manager.close_all()

    asyncio.run(scenario())
