from __future__ import annotations

from pathlib import Path
from typing import Awaitable, Callable

from .asr import DisabledASR, WhisperServer
from .audio import AudioNormalizer
from .config import Settings
from .episodes import EpisodeManager
from .llm import DisabledLLM, LlamaServer
from .models import SessionStartPayload
from .storage import SessionStorage
from .transcription import SpeechSegmenter, TranscriptionWorker


class ActiveSession:
    def __init__(
        self,
        session_id: str,
        start: SessionStartPayload,
        settings: Settings,
        backend: WhisperServer | DisabledASR | None = None,
        llm_backend: LlamaServer | DisabledLLM | None = None,
        emit: Callable[[str, dict], Awaitable[None]] | None = None,
    ) -> None:
        self.session_id = session_id
        self.start = start
        self.settings = settings
        self.state = "listening"
        self.normalizer = AudioNormalizer(
            start.audio.sample_rate, settings.ring_buffer_seconds
        )
        self.storage = SessionStorage(
            Path(settings.data_dir),
            session_id,
            start,
            debug_audio=settings.debug_audio,
            debug_limit_seconds=settings.debug_audio_limit_sec,
        )
        self.segmenter = SpeechSegmenter(settings)
        self.episodes = (
            EpisodeManager(
                start.triggers, emit, self.storage.append_event, llm=llm_backend
            ) if emit is not None else None
        )
        self.worker = (
            TranscriptionWorker(
                backend,
                settings,
                emit,
                self.storage.append_transcript,
                self.episodes.on_transcript if self.episodes else None,
                asr_corrections=[
                    (item.wrong, item.correct) for item in start.triggers.asr_corrections
                ],
            )
            if backend is not None and backend.ready and emit is not None
            else None
        )
        self._finished = False

    @property
    def asr_ready(self) -> bool:
        return self.worker.ready if self.worker else False

    async def start_worker(self) -> None:
        if self.worker:
            await self.worker.start()

    async def accept_audio(self, payload: bytes, max_bytes: int) -> dict | None:
        if self.state != "listening":
            raise ValueError("Session is not accepting audio")
        if len(payload) > max_bytes:
            raise ValueError("Binary audio message exceeds the configured limit")
        normalized = self.normalizer.process(payload)
        self.storage.append_debug_audio(normalized)
        if self.worker:
            for segment in self.segmenter.accept(normalized):
                await self.worker.submit(segment)
        if self.normalizer.stats.chunks % 4 == 0:
            return self.stats()
        return None

    def stats(self) -> dict:
        result = self.normalizer.stats.as_dict(self.start.audio.sample_rate)
        result.update(
            {
                "ring_buffer_bytes": self.normalizer.ring.size_bytes,
                "debug_audio_enabled": bool(self.storage._debug_file),
                "asr_queue_size": self.worker.queue.qsize() if self.worker else 0,
                "transcript_segments": self.storage.transcript_count,
            }
        )
        return result

    async def handle_episode_command(self, command_type: str, episode_id: str) -> bool:
        if not self.episodes:
            return False
        if command_type == "episode.extend":
            return await self.episodes.extend(episode_id)
        if command_type == "episode.dismiss":
            return await self.episodes.dismiss(episode_id)
        if command_type == "topic.mute":
            return await self.episodes.mute_topic(episode_id)
        return False

    async def finish(self, reason: str) -> None:
        if self._finished:
            return
        self._finished = True
        self.state = "stopping"
        normalized = self.normalizer.flush()
        self.storage.append_debug_audio(normalized)
        if self.worker:
            final = self.segmenter.flush()
            if final:
                await self.worker.submit(final)
            await self.worker.finish()
        if self.episodes:
            await self.episodes.close_all()
        self.state = "stopped"
        self.storage.finish(reason, self.stats())
        self.normalizer.ring = type(self.normalizer.ring)(self.normalizer.ring.max_bytes)
