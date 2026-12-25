#!/usr/bin/env python3
"""Run controlled alert examples through the real local llama.cpp model."""

from __future__ import annotations

import asyncio
import json
import time

from fon_orchestrator.config import Settings
from fon_orchestrator.llm import LlamaServer, MeetingState
from run_service import ENV_PATH  # noqa: F401 — loads project path setup for direct execution.


def load_env() -> None:
    import os

    if ENV_PATH.exists():
        for raw_line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


async def main() -> None:
    load_env()
    settings = Settings.from_env()
    if not settings.llm_enabled:
        raise SystemExit("LLM отключена настройкой FON_LLM_ENABLED=0")
    provider = LlamaServer(settings)
    try:
        await provider.start()
        if not provider.ready:
            raise SystemExit("llama-server не готов; см. data/logs/llama-server.log")

        examples = [
            (
                "direct_question",
                "Вань, можешь подсказать, можно ли на iOS заменить polling на push?",
                "strong",
                "Вань",
            ),
            (
                "mention_only",
                "Но Ваня сейчас не отвечает, вернёмся к нему позже.",
                "strong",
                "Ваня",
            ),
            (
                "new_ios_topic",
                "Давайте обсудим новую тему: как iOS-клиент должен получать статусы в фоне?",
                "domain",
                "iOS",
            ),
            (
                "irrelevant",
                "В заметке случайно осталось слово iOS, но сейчас обсуждаем только погоду.",
                "domain",
                "iOS",
            ),
        ]
        for name, text, kind, matched in examples:
            started = time.monotonic()
            result = await provider.build_alert({
                "task": "build_meeting_alert",
                "user_profile": {
                    "name": "Иван",
                    "aliases": settings_defaults(),
                    "domains": ["iOS", "айос", "ай оэс"],
                },
                "meeting_state": MeetingState(
                    meeting_summary="Обсуждают способ доставки статусов обработки файлов клиентам.",
                    current_topic="Доставка статусов в мобильные приложения",
                    topic_key="status-delivery",
                ).model_dump(mode="json"),
                "before_trigger": "Сейчас клиент периодически опрашивает API и получает статусы с задержкой.",
                "after_trigger": text,
                "trigger": {"kind": kind, "matched_text": matched},
            })
            elapsed = time.monotonic() - started
            print(f"\n{name} · {elapsed:.2f} с")
            print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
            if result.kind != name:
                raise AssertionError(f"{name}: модель вернула неожиданный kind={result.kind}")
            if name == "direct_question" and not result.question:
                raise AssertionError("direct_question: модель не выделила вопрос")
            if name == "mention_only" and result.question is not None:
                raise AssertionError("mention_only: модель создала несуществующий вопрос")

        updated = await provider.update_meeting_state({
            "previous_state": MeetingState().model_dump(mode="json"),
            "new_final_segments": [{
                "segment_id": "seg_1",
                "start_ms": 0,
                "end_ms": 2500,
                "text": "Договорились: сначала проверяем push на iOS, сроки пока не обсуждаем.",
            }],
        })
        print("\nmeeting_state")
        print(json.dumps(updated.model_dump(mode="json"), ensure_ascii=False, indent=2))
        labels = {item.segment_id: item.topic for item in updated.segment_topics}
        if labels.get("seg_1") != "iOS":
            raise AssertionError(f"meeting_state: ожидалась тематическая метка iOS, получено {labels}")
        print("\nLLM smoke OK")
    finally:
        await provider.stop()


def settings_defaults() -> list[str]:
    return ["Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин"]


if __name__ == "__main__":
    asyncio.run(main())
