import asyncio

from fon_orchestrator.episodes import EpisodeManager
from fon_orchestrator.llm import AlertCard, LLMUnavailable, MeetingState
from fon_orchestrator.models import TriggerConfig


def segment(text: str, revision: int = 1, is_final: bool = True) -> tuple[dict, bool]:
    return {
        "segment_id": "seg_1",
        "text": text,
        "start_ms": 1000,
        "end_ms": 3000,
        "revision": revision,
    }, is_final


def card(title: str = "Вопрос про iOS", kind: str = "direct_question") -> AlertCard:
    return AlertCard(
        kind=kind,
        state="ready",
        title=title,
        meeting_context="Обсуждают доставку статусов клиентам.",
        recent_context="Сейчас iOS-клиент опрашивает API.",
        question="Можно ли заменить polling на push?" if kind == "direct_question" else None,
        suggested_clarifications=[],
    )


class FakeLLM:
    ready = True

    def __init__(self, result: AlertCard | None = None) -> None:
        self.result = result or card()
        self.alert_calls = []

    async def classify_episode(self, payload: dict) -> AlertCard:
        self.alert_calls.append(payload)
        return self.result

    async def build_alert(self, payload: dict) -> AlertCard:
        self.alert_calls.append(payload)
        return self.result

    async def update_meeting_state(self, payload: dict) -> MeetingState:
        return MeetingState(
            meeting_summary="Обсуждают iOS-клиента",
            current_topic="Доставка статусов",
            topic_key="ios-status-delivery",
        )


def manager(events, stored, llm) -> EpisodeManager:
    async def emit(kind, payload):
        events.append((kind, payload))

    return EpisodeManager(TriggerConfig(), emit, lambda kind, payload: stored.append((kind, payload)), llm=llm)


def test_strong_episode_gets_llm_summary_and_updates_meeting_state() -> None:
    events, stored = [], []
    llm = FakeLLM()

    async def scenario() -> None:
        current = manager(events, stored, llm)
        await current.on_transcript(*segment("Вань, можешь подсказать по iOS?", is_final=False))
        assert events[0][0] == "alert.preview"
        assert events[0][1]["summary_available"] is False

        await current.on_transcript(*segment("Вань, можешь подсказать по iOS?", revision=2))
        await current.episode.llm_task
        update = events[-1][1]
        assert update["summary_available"] is True
        assert update["title"] == "Вопрос про iOS"
        assert update["question"] == "Можно ли заменить polling на push?"
        assert update["fallback_note"] == ""

        assert await current.finalize(current.episode.episode_id) is True
        assert events[-1][0] == "alert.final"
        assert events[-1][1]["summary_available"] is True
        await current._meeting_task
        assert current.meeting_state.topic_key == "ios-status-delivery"
        assert any(kind == "meeting.state" for kind, _ in stored)
        await current.close_all()

    asyncio.run(scenario())


def test_domain_episode_is_visible_only_after_relevant_llm_result() -> None:
    events, stored = [], []
    llm = FakeLLM(card(title="Новая тема: фоновый режим iOS", kind="new_ios_topic"))

    async def scenario() -> None:
        current = manager(events, stored, llm)
        await current.on_transcript(*segment("Обсудим фоновый режим iOS"))
        assert events == []
        await current.episode.llm_task
        assert events[0][0] == "alert.preview"
        assert events[0][1]["summary_available"] is True
        assert events[0][1]["sound"] is False
        await current.close_all()

    asyncio.run(scenario())


def test_irrelevant_domain_episode_closes_without_alert() -> None:
    events, stored = [], []
    llm = FakeLLM(card(title="Случайное упоминание", kind="irrelevant"))

    async def scenario() -> None:
        current = manager(events, stored, llm)
        await current.on_transcript(*segment("Слово iOS прозвучало случайно"))
        await current.episode.llm_task
        assert events == []
        assert current.episode.active is False
        assert any(
            kind == "episode.closed" and payload["reason"] == "irrelevant"
            for kind, payload in stored
        )
        await current.close_all()

    asyncio.run(scenario())


def test_llm_failure_keeps_strong_verbatim_alert() -> None:
    class FailingLLM(FakeLLM):
        async def classify_episode(self, payload: dict) -> AlertCard:
            raise LLMUnavailable("тестовый сбой")

        async def build_alert(self, payload: dict) -> AlertCard:
            raise LLMUnavailable("тестовый сбой")

    events, stored = [], []

    async def scenario() -> None:
        current = manager(events, stored, FailingLLM())
        await current.on_transcript(*segment("Вань, ты здесь?", is_final=False))
        await current.on_transcript(*segment("Вань, ты здесь?", revision=2))
        await current.episode.llm_task
        assert events[-1][1]["summary_available"] is False
        assert "LLM недоступна" in events[-1][1]["fallback_note"]
        await current.finalize(current.episode.episode_id)
        assert events[-1][0] == "alert.final"
        assert events[-1][1]["summary_available"] is False
        await current.close_all()

    asyncio.run(scenario())


def test_empty_llm_context_fields_fall_back_to_verbatim_segments() -> None:
    events, stored = [], []
    empty_context = AlertCard(
        kind="direct_question",
        state="ready",
        title="Вопрос про доставку статусов",
        meeting_context="",
        recent_context="",
        question="Как отправить статус?",
        suggested_clarifications=[],
    )

    async def scenario() -> None:
        current = manager(events, stored, FakeLLM(empty_context))
        before = {
            "segment_id": "seg_before",
            "text": "Обсуждаем доставку статусов клиентам.",
            "start_ms": 0,
            "end_ms": 900,
            "revision": 1,
        }
        await current.on_transcript(before, True)
        await current.on_transcript(*segment("Вань, как отправить статус?", is_final=False))
        await current.on_transcript(*segment("Вань, как отправить статус?", revision=2))
        await current.episode.llm_task
        update = events[-1][1]
        assert update["summary_available"] is True
        assert update["meeting_context"] == "Обсуждаем доставку статусов клиентам."
        assert update["recent_context"] == "Вань, как отправить статус?"
        await current.close_all()

    asyncio.run(scenario())


def test_cancelled_late_llm_result_does_not_replace_newer_card() -> None:
    class LateLLM(FakeLLM):
        first = True

        async def classify_episode(self, payload: dict) -> AlertCard:
            if self.first:
                self.first = False
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    return card(title="Устаревший ответ")
            return card(title="Актуальный ответ")

    events, stored = [], []

    async def scenario() -> None:
        current = manager(events, stored, LateLLM())
        await current.on_transcript(*segment("Вань, первый вариант?", is_final=False))
        await current.on_transcript(*segment("Вань, первый вариант?", revision=2))
        first = current.episode.llm_task
        await asyncio.sleep(0)  # Первый запрос реально начался до отмены.
        await current.on_transcript(*segment("Вань, новый вопрос?", revision=3))
        second = current.episode.llm_task
        await asyncio.gather(first, second)
        assert current.episode.llm_result.title == "Актуальный ответ"
        assert all(payload["title"] != "Устаревший ответ" for _, payload in events)
        await current.close_all()

    asyncio.run(scenario())


def test_topic_mute_suppresses_domain_but_not_strong_trigger() -> None:
    events, stored = [], []
    domain_card = AlertCard(
        kind="new_ios_topic",
        state="ready",
        title="Фоновый режим iOS",
        topic_key="ios-background",
    )

    async def scenario() -> None:
        current = manager(events, stored, FakeLLM(domain_card))
        current.config.domain_cooldown_sec = 0
        await current.on_transcript(*segment("Обсудим фоновый режим iOS"))
        await current.episode.llm_task
        episode_id = current.episode.episode_id
        assert await current.mute_topic(episode_id) is True
        assert current.muted_topics["ios-background"] > 0

        another = segment("Снова говорим про iOS", revision=1)[0]
        another["segment_id"] = "seg_domain_2"
        await current.on_transcript(another, True)
        assert any(
            kind == "trigger.suppressed" and payload.get("reason") == "topic_muted"
            for kind, payload in stored
        )

        strong = segment("Вань, ты здесь?", revision=1)[0]
        strong["segment_id"] = "seg_strong_2"
        await current.on_transcript(strong, True)
        assert current.episode.kind == "strong"
        assert current.episode.episode_id != episode_id
        await current.episode.llm_task
        assert await current.finalize(current.episode.episode_id) is True
        await current._meeting_task

        # Даже после смены предыдущего эпизода LLM закрывает muted topic до показа.
        repeated = segment("Фоновый режим iOS снова обсуждаем", revision=1)[0]
        repeated["segment_id"] = "seg_domain_3"
        await current.on_transcript(repeated, True)
        repeated_episode = current.episode
        await repeated_episode.llm_task
        assert repeated_episode.kind == "domain"
        assert repeated_episode.active is False
        assert repeated_episode.visible is False
        assert any(
            kind == "episode.closed" and payload.get("reason") == "topic_muted"
            and payload.get("episode_id") == repeated_episode.episode_id
            for kind, payload in stored
        )
        await current.close_all()

    asyncio.run(scenario())


def test_polish_alert_strips_address_and_dedupes_title_and_clarifications() -> None:
    from fon_orchestrator.llm import polish_alert

    raw = AlertCard(
        kind="direct_question",
        state="ready",
        title="Как работают звуки?",
        meeting_context="",
        recent_context="Вань, как работают звуки?",
        question="Вань, как работают звуки?",
        suggested_clarifications=["Звуки работают по какому принципу?", "Речь про веб или мобильный клиент?"],
    )
    result = polish_alert(raw, {
        "user_profile": {"aliases": ["Ваня", "Вань"]},
        "meeting_state": {"meeting_summary": "Обсуждают звуковые уведомления."},
    })
    assert result.question == "Как работают звуки?"
    assert result.title == "Вопрос к вам"
    assert result.recent_context == ""
    assert result.meeting_context == "Обсуждают звуковые уведомления."
    assert result.suggested_clarifications == ["Речь про веб или мобильный клиент?"]


def test_meeting_state_updates_in_background_before_any_episode() -> None:
    events, stored = [], []
    llm = FakeLLM()

    async def scenario() -> None:
        current = manager(events, stored, llm)
        for index in range(4):
            await current.on_transcript({
                "segment_id": f"seg_{index}", "text": f"Обсуждаем доставку статусов {index}",
                "start_ms": index * 1000, "end_ms": index * 1000 + 900, "revision": 1,
            }, True)
        assert current._meeting_task is not None
        await current._meeting_task
        assert current.meeting_state.topic_key == "ios-status-delivery"
        assert current._pending_state == []

        await current.on_transcript(*segment("Вань, как отправить статус?", revision=2))
        await current.episode.llm_task
        payload = llm.alert_calls[-1]
        assert payload["meeting_state"]["meeting_summary"] == "Обсуждают iOS-клиента"
        assert "Обсуждаем доставку статусов 0" in payload["before_trigger"]
        await current.close_all()

    asyncio.run(scenario())
