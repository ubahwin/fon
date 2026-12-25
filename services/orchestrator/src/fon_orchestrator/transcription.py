from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import dataclass
import logging
import re
import time
from typing import Awaitable, Callable

import numpy as np

from .asr import ASRUnavailable, WhisperServer
from .config import Settings

logger = logging.getLogger("fon.transcription")


@dataclass(frozen=True)
class AudioSegment:
    segment_id: str
    pcm: bytes
    start_ms: int
    end_ms: int
    is_final: bool


class SpeechSegmenter:
    """RMS VAD for the normalized 16 kHz mono stream."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.rate = 16000
        self.total_samples = 0
        self.current = bytearray()
        self.pre_roll = bytearray()
        self.active = False
        self.start_ms = 0
        self.speech_samples = 0
        self.silence_ms = 0
        self.last_partial_ms = 0
        self.counter = 0
        self.current_segment_id: str | None = None

    def _ms(self, samples: int) -> int:
        return round(samples * 1000 / self.rate)

    def accept(self, pcm: bytes) -> list[AudioSegment]:
        if not pcm or len(pcm) % 2:
            return []
        samples = np.frombuffer(pcm, dtype="<i2")
        if not len(samples):
            return []
        normalized = samples.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(np.square(normalized), dtype=np.float64)))
        is_speech = rms >= self.settings.vad_threshold
        chunk_start_ms = self._ms(self.total_samples)
        chunk_end_ms = self._ms(self.total_samples + len(samples))
        self.total_samples += len(samples)
        chunk_ms = chunk_end_ms - chunk_start_ms
        emitted: list[AudioSegment] = []

        if not self.active:
            if is_speech:
                pre_roll_ms = self._ms(len(self.pre_roll) // 2)
                self.current = bytearray(self.pre_roll + pcm)
                self.start_ms = max(0, chunk_start_ms - pre_roll_ms)
                self.active = True
                self.counter += 1
                self.current_segment_id = f"seg_{self.counter:06d}"
                self.speech_samples = len(samples)
                self.silence_ms = 0
                self.last_partial_ms = self.start_ms
            else:
                self._remember_pre_roll(pcm)
                return emitted
        else:
            self.current.extend(pcm)
            if is_speech:
                self.speech_samples += len(samples)
                self.silence_ms = 0
            else:
                self.silence_ms += chunk_ms

        self._remember_pre_roll(pcm)
        duration_ms = chunk_end_ms - self.start_ms

        if duration_ms >= self.settings.vad_max_segment_ms:
            finished = self._finish_current(chunk_end_ms)
            if finished:
                emitted.append(finished)
            overlap_bytes = self.settings.vad_overlap_ms * self.rate * 2 // 1000
            overlap = bytes(self.current[-overlap_bytes:]) if overlap_bytes else b""
            self.current = bytearray(overlap)
            self.start_ms = max(0, chunk_end_ms - self.settings.vad_overlap_ms)
            self.active = bool(overlap)
            self.counter += 1
            self.current_segment_id = f"seg_{self.counter:06d}"
            self.speech_samples = len(overlap) // 2
            self.silence_ms = 0
            self.last_partial_ms = self.start_ms
        elif (
            is_speech
            and chunk_end_ms - self.last_partial_ms >= self.settings.asr_partial_interval_ms
            and self._ms(self.speech_samples) >= self.settings.vad_min_speech_ms
            and self.current_segment_id
        ):
            emitted.append(AudioSegment(
                self.current_segment_id, bytes(self.current), self.start_ms, chunk_end_ms, False
            ))
            self.last_partial_ms = chunk_end_ms
        elif self.silence_ms >= self.settings.vad_silence_ms:
            post_roll_ms = min(200, self.silence_ms)
            trim_ms = max(0, self.silence_ms - post_roll_ms)
            finished = self._finish_current(chunk_end_ms, trim_ms)
            if finished:
                emitted.append(finished)
            self.current.clear()
            self.active = False
            self.current_segment_id = None
            self.speech_samples = 0
            self.silence_ms = 0

        return emitted

    def _finish_current(self, end_ms: int, trim_ms: int = 0) -> AudioSegment | None:
        if self._ms(self.speech_samples) < self.settings.vad_min_speech_ms:
            return None
        trim_bytes = trim_ms * self.rate * 2 // 1000
        pcm = bytes(self.current[: len(self.current) - trim_bytes] if trim_bytes else self.current)
        final_end_ms = max(self.start_ms + 1, end_ms - trim_ms)
        if not pcm or not self.current_segment_id:
            return None
        return AudioSegment(self.current_segment_id, pcm, self.start_ms, final_end_ms, True)

    def _remember_pre_roll(self, pcm: bytes) -> None:
        self.pre_roll.extend(pcm)
        max_bytes = self.settings.vad_pre_roll_ms * self.rate * 2 // 1000
        if len(self.pre_roll) > max_bytes:
            del self.pre_roll[: len(self.pre_roll) - max_bytes]

    def flush(self, end_ms: int | None = None) -> AudioSegment | None:
        if not self.active:
            return None
        final_end_ms = self._ms(self.total_samples) if end_ms is None else end_ms
        return self._finish_current(final_end_ms)


class TranscriptPostprocessor:
    DEFAULT_CORRECTIONS = [("айос", "iOS"), ("ай ос", "iOS"), ("ай оэс", "iOS")]
    SUBTITLE_CREDIT_PATTERNS = (
        re.compile(
            r"^субтитры\s+(?:сделал[аи]?|создал[аи]?|подготовил[аи]?)\s+"
            r"[A-Za-zА-Яа-яЁё][\w.-]*[.!?]*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^редактор\s+субтитров\s+(?:[A-Za-zА-Яа-яЁё]\.)?\s*"
            r"[A-Za-zА-Яа-яЁё-]+"
            r"(?:\s+корректор\s+(?:[A-Za-zА-Яа-яЁё]\.)?\s*"
            r"[A-Za-zА-Яа-яЁё-]+)?[.!?]*$",
            re.IGNORECASE,
        ),
    )

    def __init__(self, corrections: list[tuple[str, str]] | None = None) -> None:
        self.previous_final = ""
        self.corrections = self.DEFAULT_CORRECTIONS if corrections is None else corrections

    def correct(self, text: str) -> str:
        text = re.sub(r"\s+", " ", text).strip()
        if any(pattern.fullmatch(text) for pattern in self.SUBTITLE_CREDIT_PATTERNS):
            return ""
        for wrong, correct in self.corrections:
            source = re.escape(wrong.strip()).replace(r"\ ", r"\s+")
            if source:
                text = re.sub(
                    rf"(?<![\w]){source}(?![\w])", lambda _: correct, text, flags=re.IGNORECASE
                )
        text = re.sub(r"(?i)\bваня\b", "Ваня", text)
        text = re.sub(r"(?i)\bвань\b", "Вань", text)
        text = re.sub(r"(?i)\bванёк\b", "Ванёк", text)
        return text

    @staticmethod
    def _normalized_words(text: str) -> list[str]:
        return [word.casefold().replace("ё", "е") for word in re.findall(r"\w+", text)]

    def remove_overlap(self, text: str) -> str:
        if not self.previous_final:
            return text
        previous = self._normalized_words(self.previous_final)
        current_matches = list(re.finditer(r"\w+", text))
        current = self._normalized_words(text)
        for size in range(min(12, len(previous), len(current)), 0, -1):
            if previous[-size:] == current[:size]:
                return text[current_matches[size - 1].end():].lstrip(" ,.;:!?—-")
        return text

    def process(self, text: str, is_final: bool) -> str:
        corrected = self.correct(text)
        if not is_final:
            return corrected
        deduplicated = self.remove_overlap(corrected)
        if deduplicated:
            self.previous_final = deduplicated
        return deduplicated


class TranscriptionWorker:
    def __init__(
        self,
        backend: WhisperServer,
        settings: Settings,
        emit: Callable[[str, dict], Awaitable[None]],
        store: Callable[[dict], None],
        on_segment: Callable[[dict, bool], Awaitable[None]] | None = None,
        asr_corrections: list[tuple[str, str]] | None = None,
    ) -> None:
        self.backend = backend
        self.settings = settings
        self.emit = emit
        self.store = store
        self.on_segment = on_segment
        self.queue: asyncio.Queue[AudioSegment] = asyncio.Queue(maxsize=settings.asr_queue_size)
        self.revisions: dict[str, int] = {}
        self.postprocessor = TranscriptPostprocessor(asr_corrections)
        self.task: asyncio.Task | None = None
        self.accepting = False
        self.failed = False

    @property
    def ready(self) -> bool:
        return self.backend.ready and not self.failed

    async def start(self) -> None:
        self.accepting = True
        self.task = asyncio.create_task(self._run(), name="fon-transcription")

    async def submit(self, segment: AudioSegment) -> None:
        if not self.accepting:
            return
        if segment.is_final:
            # Finals apply backpressure and are never discarded.
            await self.queue.put(segment)
        else:
            try:
                self.queue.put_nowait(segment)
            except asyncio.QueueFull:
                logger.warning("ASR-очередь занята: пропущен partial %s", segment.segment_id)

    async def _run(self) -> None:
        while True:
            segment = await self.queue.get()
            try:
                started = time.monotonic()
                raw_text = await asyncio.wait_for(
                    self.backend.transcribe(segment.pcm), timeout=self.settings.asr_timeout_sec
                )
                text = self.postprocessor.process(raw_text, segment.is_final)
                if not text:
                    continue
                revision = self.revisions.get(segment.segment_id, 0) + 1
                self.revisions[segment.segment_id] = revision
                payload = {
                    "segment_id": segment.segment_id,
                    "start_ms": segment.start_ms,
                    "end_ms": segment.end_ms,
                    "speaker_id": None,
                    "text": text,
                    "raw_text": raw_text,
                    "revision": revision,
                    "is_final": segment.is_final,
                    "inference_ms": round((time.monotonic() - started) * 1000),
                }
                if segment.is_final:
                    self.store(payload)
                    await self.emit("transcript.final", payload)
                else:
                    await self.emit("transcript.partial", payload)
                if self.on_segment:
                    await self.on_segment(payload, segment.is_final)
                if self.failed and self.backend.ready:
                    self.failed = False
                    await self.emit("asr.status", {"ready": True, "queue_size": self.queue.qsize()})
            except (ASRUnavailable, asyncio.TimeoutError) as exc:
                self.failed = True
                logger.warning("ASR сегмент %s: %s", segment.segment_id, exc)
                await self.emit("asr.status", {
                    "ready": False,
                    "error": "Распознавание временно недоступно; аудиозахват продолжается",
                    "queue_size": self.queue.qsize(),
                })
            except Exception:
                logger.exception("Неожиданная ошибка ASR")
            finally:
                self.queue.task_done()

    async def finish(self) -> None:
        self.accepting = False
        if not self.task:
            return
        try:
            await asyncio.wait_for(self.queue.join(), timeout=20)
        except asyncio.TimeoutError:
            await self.emit("asr.status", {
                "ready": False,
                "error": "Остановка: часть аудио не дождалась распознавания за 20 секунд",
                "queue_size": self.queue.qsize(),
            })
        self.task.cancel()
        with suppress(asyncio.CancelledError):
            await self.task
        self.task = None
