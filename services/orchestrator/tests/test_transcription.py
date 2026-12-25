import asyncio

import numpy as np

from fon_orchestrator.config import Settings
from fon_orchestrator.transcription import (
    AudioSegment,
    SpeechSegmenter,
    TranscriptionWorker,
    TranscriptPostprocessor,
)


def chunk(amplitude: int = 8000) -> bytes:
    return np.full(4000, amplitude, dtype="<i2").tobytes()


def test_vad_emits_related_partial_and_final_after_pause() -> None:
    segmenter = SpeechSegmenter(Settings())
    partials = []
    for _ in range(12):
        partials.extend(segmenter.accept(chunk()))
    finals = []
    for _ in range(4):
        finals.extend(segmenter.accept(chunk(0)))

    assert len(partials) == 1
    assert len(finals) == 1
    assert partials[0].segment_id == finals[0].segment_id
    assert partials[0].is_final is False
    assert finals[0].is_final is True
    assert finals[0].start_ms == 0
    assert finals[0].end_ms == 3200


def test_vad_discards_short_noise_and_overlaps_forced_cut() -> None:
    short = SpeechSegmenter(Settings())
    short.accept(chunk())
    for _ in range(4):
        assert short.accept(chunk(0)) == []
    assert short.flush() is None

    segmenter = SpeechSegmenter(Settings())
    segments = []
    for _ in range(32):
        segments.extend(segmenter.accept(chunk()))
    assert segments[-1].is_final
    assert segments[-1].end_ms == 8000
    following = segmenter.flush()
    assert following is not None
    assert following.segment_id != segments[-1].segment_id
    assert following.start_ms == 7250


def test_postprocessor_corrects_only_terms_and_removes_overlap() -> None:
    processor = TranscriptPostprocessor()
    assert processor.process("ваня, айос готов", False) == "Ваня, iOS готов"
    assert processor.process("Обсуждаем iOS и backend", True) == "Обсуждаем iOS и backend"
    assert processor.process("iOS и backend сейчас проверим", True) == "сейчас проверим"


def test_postprocessor_uses_custom_asr_corrections_for_whole_phrases() -> None:
    processor = TranscriptPostprocessor([("поллинг", "polling"), ("ай о с", "iOS")])
    assert processor.process("Поллинг и ай о с", False) == "polling и iOS"
    assert processor.process("каполлинг оставляем", False) == "каполлинг оставляем"
    assert processor.process("Сегодня проверим", True) == "Сегодня проверим"


def test_postprocessor_drops_only_whole_subtitle_credit_artifacts() -> None:
    artifacts = (
        "Субтитры сделал DimaTorzok",
        "Субтитры создал А.Семкин.",
        "Редактор субтитров А.Семкин Корректор А.Егорова",
        "Редактор субтитров Семкин",
    )
    for artifact in artifacts:
        processor = TranscriptPostprocessor()
        assert processor.process(artifact, False) == ""
        assert processor.process(artifact, True) == ""

    processor = TranscriptPostprocessor()
    assert processor.process("Обсудим, кто сделал субтитры", True) == "Обсудим, кто сделал субтитры"
    assert processor.process("Редактор субтитров не работает", True) == "Редактор субтитров не работает"
    assert processor.process("Субтитры сделал DimaTorzok, теперь обсудим релиз", True) != ""


def test_worker_drops_artifacts_before_storage_and_triggers() -> None:
    class FakeASR:
        ready = True

        async def transcribe(self, pcm: bytes) -> str:
            return "Субтитры сделал DimaTorzok"

    events = []
    stored = []
    triggered = []

    async def scenario() -> None:
        async def emit(kind, payload):
            events.append((kind, payload))

        async def on_segment(payload, is_final):
            triggered.append((payload, is_final))

        worker = TranscriptionWorker(FakeASR(), Settings(), emit, stored.append, on_segment)
        await worker.start()
        await worker.submit(AudioSegment("seg_000001", chunk(), 0, 500, True))
        await worker.finish()

    asyncio.run(scenario())
    assert events == []
    assert stored == []
    assert triggered == []


def test_worker_revises_partial_and_stores_only_final() -> None:
    class FakeASR:
        ready = True

        async def transcribe(self, pcm: bytes) -> str:
            return "ваня, айос готов"

    events = []
    stored = []

    async def scenario() -> None:
        async def emit(kind, payload):
            events.append((kind, payload))

        worker = TranscriptionWorker(FakeASR(), Settings(), emit, stored.append)
        await worker.start()
        segment = AudioSegment("seg_000001", chunk(), 0, 250, False)
        await worker.submit(segment)
        await worker.submit(AudioSegment("seg_000001", chunk(), 0, 500, True))
        await worker.finish()

    asyncio.run(scenario())
    assert [kind for kind, _ in events] == ["transcript.partial", "transcript.final"]
    assert [event[1]["revision"] for event in events] == [1, 2]
    assert events[-1][1]["text"] == "Ваня, iOS готов"
    assert len(stored) == 1
    assert stored[0]["raw_text"] == "ваня, айос готов"
