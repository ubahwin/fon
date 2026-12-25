from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import time
from typing import Awaitable, Callable

from .llm import AlertCard, DisabledLLM, LlamaServer, MeetingState
from .models import TriggerConfig
from .triggers import find_trigger_details

logger = logging.getLogger("fon.episodes")

# Скользящее окно недавнего контекста, которое уходит в LLM вместе с эпизодом.
CONTEXT_WINDOW_MS = 60_000
CONTEXT_WINDOW_MAX_SEGMENTS = 12
# Общий контекст встречи обновляется фоном, а не только после эпизодов:
# иначе к первому обращению LLM ничего не знает о встрече.
MEETING_UPDATE_EVERY_SEGMENTS = 4
MEETING_UPDATE_MIN_INTERVAL_SEC = 20
MEETING_UPDATE_MAX_BATCH = 40


@dataclass
class Episode:
    episode_id: str
    kind: str
    matched_text: str
    trigger_audio_ms: int
    detected_at: str
    before: list[dict]
    created_monotonic: float
    deadline: float
    hard_deadline: float
    topic_key: str = "general"
    after: dict[str, dict] = field(default_factory=dict)
    active: bool = True
    visible: bool = False
    revision: int = 0
    timer: asyncio.Task | None = None
    last_update: float = 0
    llm_task: asyncio.Task | None = None
    llm_generation: int = 0
    llm_result: AlertCard | None = None
    llm_error: str | None = None


class EpisodeManager:
    def __init__(
        self,
        config: TriggerConfig,
        emit: Callable[[str, dict], Awaitable[None]],
        store_event: Callable[[str, dict], None],
        llm: LlamaServer | DisabledLLM | None = None,
    ) -> None:
        self.config = config
        self.emit = emit
        self.store_event = store_event
        self.llm = llm
        self.recent: list[dict] = []
        self.episode: Episode | None = None
        self.counter = 0
        self.last_closed: dict[str, float] = {}
        self.muted_topics: dict[str, float] = {}
        self.meeting_state = MeetingState()
        self._pending_state: list[dict] = []
        self._meeting_task: asyncio.Task | None = None
        self._last_meeting_update = 0.0

    def _recent_text(self, items: list[dict]) -> str:
        return "\n".join(item["text"] for item in items if item.get("text"))

    def _append_recent(self, segment: dict, is_final: bool) -> None:
        if not is_final:
            return
        self.recent.append({
            "segment_id": segment["segment_id"],
            "start_ms": segment["start_ms"],
            "end_ms": segment["end_ms"],
            "text": segment["text"],
        })
        self._pending_state.append(dict(segment))
        latest_end = segment["end_ms"]
        self.recent = [item for item in self.recent if item["end_ms"] >= latest_end - 120_000][-50:]
        self._maybe_schedule_meeting_update()

    def _context_window(self, until_ms: int) -> list[dict]:
        start = until_ms - CONTEXT_WINDOW_MS
        return [item for item in self.recent if item["end_ms"] >= start][-CONTEXT_WINDOW_MAX_SEGMENTS:]

    def _maybe_schedule_meeting_update(self) -> None:
        if self.episode and self.episode.active:
            return
        if self._meeting_task and not self._meeting_task.done():
            return
        if len(self._pending_state) < MEETING_UPDATE_EVERY_SEGMENTS:
            return
        if time.monotonic() - self._last_meeting_update < MEETING_UPDATE_MIN_INTERVAL_SEC:
            return
        self._schedule_meeting_update()

    def _cooldown_key(self, kind: str) -> str:
        return "strong" if kind == "strong" else "domain"

    def _cooldown_allows(self, kind: str) -> bool:
        key = self._cooldown_key(kind)
        cooldown = self.config.strong_cooldown_sec if kind == "strong" else self.config.domain_cooldown_sec
        return time.monotonic() - self.last_closed.get(key, -1_000_000) >= cooldown

    def _muted_topic(self) -> str | None:
        keys = [self.meeting_state.topic_key]
        if self.episode and self.episode.kind == "domain":
            keys.append(self.episode.topic_key)
        now = time.monotonic()
        return next((key for key in keys if self.muted_topics.get(key, 0) > now), None)

    def _add_text(self, episode: Episode, segment: dict) -> None:
        existing = episode.after.get(segment["segment_id"])
        if existing and existing.get("revision", 0) > segment.get("revision", 0):
            return
        episode.after[segment["segment_id"]] = segment

    def _body(self, episode: Episode) -> str:
        before = episode.before[-2:]
        after = list(episode.after.values())[-3:]
        return self._recent_text([*before, *after])

    def _payload(self, episode: Episode, state: str) -> dict:
        after = list(episode.after.values())
        heuristic_question = next((item["text"] for item in reversed(after) if "?" in item["text"]), None)
        source_end = max((item["end_ms"] for item in after), default=episode.trigger_audio_ms)
        now = time.monotonic()
        result = episode.llm_result
        fallback = "Дословный контекст, LLM ещё формирует выжимку"
        if episode.llm_error:
            fallback = "LLM недоступна · показан дословный контекст"
        return {
            "episode_id": episode.episode_id,
            "kind": result.kind if result else (
                "addressed_to_user" if episode.kind == "strong" else "new_ios_topic"
            ),
            "title": result.title if result else (
                f"Вас упомянули: {episode.matched_text}"
                if episode.kind == "strong" else "Новая тема: iOS"
            ),
            "body": (
                result.question or result.recent_context or self._body(episode)
                if result else self._body(episode)
            ),
            "meeting_context": (
                result.meeting_context
                or self.meeting_state.meeting_summary
                or self._recent_text(episode.before)
                if result else self.meeting_state.meeting_summary or self._recent_text(episode.before)
            ),
            "recent_context": (
                result.recent_context or self._recent_text(after)
                if result else self._recent_text(after)
            ),
            "question": result.question if result else heuristic_question,
            "state": state,
            "llm_state": result.state if result else None,
            "revision": episode.revision,
            "trigger": {
                "kind": episode.kind,
                "matched_text": episode.matched_text,
                "audio_time_ms": episode.trigger_audio_ms,
                "detected_at": episode.detected_at,
            },
            "source_range": {"start_ms": episode.trigger_audio_ms, "end_ms": source_end},
            "actions": ["focus_meeting", "extend_episode", "dismiss"],
            "sound": episode.kind == "strong",
            "can_extend": episode.active and now < episode.hard_deadline,
            "remaining_ms": max(0, round((episode.deadline - now) * 1000)) if episode.active else 0,
            "summary_available": result is not None,
            "topic_key": episode.topic_key,
            "suggested_clarifications": result.suggested_clarifications if result else [],
            "fallback_note": "" if result else fallback,
        }

    async def _emit_alert(self, event_type: str, episode: Episode, state: str) -> None:
        episode.revision += 1
        payload = self._payload(episode, state)
        await self.emit(event_type, payload)
        self.store_event(event_type, payload)

    def _llm_input(self, episode: Episode) -> dict:
        return {
            "task": "build_meeting_alert",
            "user_profile": {
                "name": self.config.user_name,
                "aliases": self.config.strong,
                "domains": self.config.domain,
            },
            "meeting_state": self.meeting_state.model_dump(mode="json"),
            "before_trigger": self._recent_text(episode.before),
            "after_trigger": self._recent_text(list(episode.after.values())),
            "trigger": {
                "kind": episode.kind,
                "matched_text": episode.matched_text,
            },
        }

    def _cancel_llm(self, episode: Episode) -> None:
        episode.llm_generation += 1
        task = episode.llm_task
        episode.llm_task = None
        # _close_silently может выполняться внутри самой LLM-задачи.
        if task and task is not asyncio.current_task():
            task.cancel()

    def _schedule_llm(self, episode: Episode) -> None:
        if not self.llm or not self.llm.ready or not episode.active:
            return
        self._cancel_llm(episode)
        generation = episode.llm_generation
        request = self._llm_input(episode)
        episode.llm_task = asyncio.create_task(
            self._run_llm(episode, generation, request),
            name=f"fon-alert-{episode.episode_id}",
        )

    async def _run_llm(self, episode: Episode, generation: int, request: dict) -> None:
        try:
            assert self.llm is not None
            result = await self.llm.classify_episode(request)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if self.episode is not episode or generation != episode.llm_generation or not episode.active:
                return
            episode.llm_error = str(exc)
            logger.warning("LLM эпизода %s недоступна: %s", episode.episode_id, type(exc).__name__)
            self.store_event("llm.error", {
                "episode_id": episode.episode_id,
                "operation": "build_alert",
                "error_type": type(exc).__name__,
            })
            if episode.kind == "domain" and not episode.visible:
                episode.visible = True
                await self._emit_alert("alert.preview", episode, "listening")
            elif episode.visible:
                await self._emit_alert("alert.update", episode, "listening")
            return

        if self.episode is not episode or generation != episode.llm_generation or not episode.active:
            return
        episode.llm_result = result
        episode.topic_key = result.topic_key
        episode.llm_error = None
        muted = self.muted_topics.get(result.topic_key, 0) > time.monotonic()
        if episode.kind == "domain" and (result.kind == "irrelevant" or muted):
            await self._close_silently(episode, "irrelevant" if result.kind == "irrelevant" else "topic_muted")
        elif not episode.visible:
            episode.visible = True
            await self._emit_alert("alert.preview", episode, "listening")
        else:
            await self._emit_alert("alert.update", episode, "listening")

    async def on_transcript(self, segment: dict, is_final: bool) -> None:
        episode = self.episode
        details = find_trigger_details(segment["text"], self.config.strong, self.config.domain)
        if episode and episode.active:
            # Прямое обращение важнее незавершённой или уже видимой доменной темы.
            if episode.kind == "domain" and details and details["kind"] == "strong":
                await self._close_silently(episode, "strong_override")
            else:
                self._add_text(episode, segment)
                if is_final and self.llm and self.llm.ready:
                    self._schedule_llm(episode)
                elif episode.kind == "domain" and not episode.visible and is_final:
                    episode.visible = True
                    await self._emit_alert("alert.preview", episode, "listening")
                elif episode.visible and time.monotonic() - episode.last_update >= 2:
                    episode.last_update = time.monotonic()
                    await self._emit_alert("alert.update", episode, "listening")
                self._append_recent(segment, is_final)
                return

        muted_topic = self._muted_topic() if details and details["kind"] == "domain" else None
        if muted_topic:
            self.store_event("trigger.suppressed", {
                "kind": "domain", "matched_text": details["matched_text"],
                "reason": "topic_muted", "topic_key": muted_topic,
            })
        elif details and self._cooldown_allows(details["kind"]):
            self._cancel_meeting_update()
            now = time.monotonic()
            duration = max(1, segment["end_ms"] - segment["start_ms"])
            trigger_audio_ms = round(
                segment["start_ms"]
                + duration * details["match_start"] / max(1, details["normalized_length"])
            )
            self.counter += 1
            episode = Episode(
                episode_id=f"episode_{self.counter:06d}",
                kind=details["kind"],
                matched_text=details["matched_text"],
                trigger_audio_ms=trigger_audio_ms,
                detected_at=datetime.now(timezone.utc).isoformat(),
                before=self._context_window(segment["start_ms"]),
                created_monotonic=now,
                last_update=now,
                topic_key=self.meeting_state.topic_key,
                deadline=now + self.config.episode_default_sec,
                hard_deadline=now + self.config.episode_hard_cap_sec,
            )
            self.episode = episode
            self._add_text(episode, segment)
            trigger_payload = self._payload(episode, "detected")["trigger"]
            self.store_event("trigger.detected", {
                "episode_id": episode.episode_id, **trigger_payload,
            })
            logger.info(
                "%s: %s, аудио=%d мс, episode=%s",
                episode.kind, episode.matched_text, trigger_audio_ms, episode.episode_id,
            )
            if episode.kind == "strong":
                episode.visible = True
                await self._emit_alert("alert.preview", episode, "listening")
            elif is_final and not (self.llm and self.llm.ready):
                episode.visible = True
                await self._emit_alert("alert.preview", episode, "listening")
            episode.timer = asyncio.create_task(self._deadline(episode))
            if is_final:
                self._schedule_llm(episode)
        elif details:
            self.store_event("trigger.suppressed", {
                "kind": details["kind"], "matched_text": details["matched_text"], "reason": "cooldown",
            })

        self._append_recent(segment, is_final)

    async def _deadline(self, episode: Episode) -> None:
        try:
            while episode.active:
                await asyncio.sleep(max(0, episode.deadline - time.monotonic()))
                if episode.active and time.monotonic() >= episode.deadline:
                    await self.finalize(episode.episode_id)
                    return
        except asyncio.CancelledError:
            return

    async def finalize(self, episode_id: str) -> bool:
        episode = self.episode
        if not episode or episode.episode_id != episode_id or not episode.active:
            return False
        episode.active = False
        self._cancel_llm(episode)
        self.last_closed[self._cooldown_key(episode.kind)] = time.monotonic()

        if self.llm and self.llm.ready:
            try:
                result = await self.llm.build_alert(self._llm_input(episode))
                episode.topic_key = result.topic_key
                muted = self.muted_topics.get(result.topic_key, 0) > time.monotonic()
                if episode.kind == "domain" and (result.kind == "irrelevant" or muted):
                    reason = "irrelevant" if result.kind == "irrelevant" else "topic_muted"
                    self.store_event("episode.closed", {"episode_id": episode_id, "reason": reason})
                    self._schedule_meeting_update()
                    return True
                episode.llm_result = result
                episode.llm_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                episode.llm_error = str(exc)
                self.store_event("llm.error", {
                    "episode_id": episode.episode_id,
                    "operation": "build_alert_final",
                    "error_type": type(exc).__name__,
                })

        if not episode.visible:
            episode.visible = True
        await self._emit_alert("alert.final", episode, "ready")
        self.store_event("episode.closed", {"episode_id": episode_id, "reason": "deadline"})
        self._schedule_meeting_update()
        return True

    async def _close_silently(self, episode: Episode, reason: str) -> None:
        if not episode.active:
            return
        was_visible = episode.visible
        episode.active = False
        self._cancel_llm(episode)
        if episode.timer:
            episode.timer.cancel()
        self.last_closed[self._cooldown_key(episode.kind)] = time.monotonic()
        if was_visible:
            await self.emit("episode.closed", {
                "episode_id": episode.episode_id, "revision": episode.revision + 1,
            })
        self.store_event("episode.closed", {"episode_id": episode.episode_id, "reason": reason})
        self._schedule_meeting_update()

    async def extend(self, episode_id: str) -> bool:
        episode = self.episode
        now = time.monotonic()
        if not episode or episode.episode_id != episode_id or now >= episode.hard_deadline:
            return False
        episode.deadline = min(now + 10, episode.hard_deadline)
        episode.active = True
        episode.last_update = now
        if episode.timer:
            episode.timer.cancel()
        episode.timer = asyncio.create_task(self._deadline(episode))
        await self._emit_alert("alert.update", episode, "listening")
        return True

    async def mute_topic(self, episode_id: str, duration_sec: int = 1800) -> bool:
        episode = self.episode
        if not episode or episode.episode_id != episode_id or episode.kind != "domain":
            return False
        self.muted_topics[episode.topic_key] = time.monotonic() + duration_sec
        self.store_event("topic.muted", {
            "episode_id": episode_id,
            "topic_key": episode.topic_key,
            "duration_sec": duration_sec,
        })
        if episode.active:
            await self._close_silently(episode, "topic_muted")
        return True

    async def dismiss(self, episode_id: str) -> bool:
        episode = self.episode
        if not episode or episode.episode_id != episode_id:
            return False
        episode.active = False
        self._cancel_llm(episode)
        if episode.timer:
            episode.timer.cancel()
        self.last_closed[self._cooldown_key(episode.kind)] = time.monotonic()
        await self.emit("episode.closed", {"episode_id": episode_id, "revision": episode.revision + 1})
        self.store_event("episode.closed", {"episode_id": episode_id, "reason": "dismissed"})
        self._schedule_meeting_update()
        return True

    def _cancel_meeting_update(self) -> None:
        if self._meeting_task:
            self._meeting_task.cancel()
            self._meeting_task = None

    def _schedule_meeting_update(self) -> None:
        if not self.llm or not self.llm.ready or not self._pending_state:
            return
        self._cancel_meeting_update()
        self._meeting_task = asyncio.create_task(
            self._run_meeting_update(), name="fon-meeting-state"
        )

    async def _run_meeting_update(self) -> None:
        # При долгой недоступности LLM не раздуваем запрос: старые фразы уже в истории.
        if len(self._pending_state) > MEETING_UPDATE_MAX_BATCH:
            del self._pending_state[: len(self._pending_state) - MEETING_UPDATE_MAX_BATCH]
        snapshot = [{"segment_id": item["segment_id"], "text": item["text"]} for item in self._pending_state]
        previous = self.meeting_state.model_copy(deep=True)
        self._last_meeting_update = time.monotonic()
        try:
            assert self.llm is not None
            result = await self.llm.update_meeting_state({
                "previous_state": previous.model_dump(mode="json"),
                "new_final_segments": snapshot,
            })
            self.meeting_state = result
            del self._pending_state[: len(snapshot)]
            self.store_event("meeting.state", result.model_dump(mode="json"))
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Обновление состояния встречи отложено: %s", type(exc).__name__)
            self.store_event("llm.error", {
                "operation": "update_meeting_state", "error_type": type(exc).__name__,
            })

    async def close_all(self) -> None:
        if self.episode and self.episode.active:
            await self.finalize(self.episode.episode_id)
        if self.episode and self.episode.timer:
            self.episode.timer.cancel()
        self._cancel_meeting_update()
        if self.episode and self.episode.llm_task:
            self.episode.llm_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.episode.llm_task
