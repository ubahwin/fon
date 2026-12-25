from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import soxr


class AudioFormatError(ValueError):
    pass


class AudioRingBuffer:
    def __init__(self, max_bytes: int) -> None:
        if max_bytes < 1:
            raise ValueError("Buffer size must be positive")
        self.max_bytes = max_bytes
        self._chunks: deque[bytes] = deque()
        self.size_bytes = 0

    def append(self, chunk: bytes) -> None:
        if not chunk:
            return
        if len(chunk) > self.max_bytes:
            chunk = chunk[-self.max_bytes :]
        self._chunks.append(chunk)
        self.size_bytes += len(chunk)
        while self.size_bytes > self.max_bytes:
            excess = self.size_bytes - self.max_bytes
            first = self._chunks.popleft()
            self.size_bytes -= len(first)
            if excess < len(first):
                remaining = first[excess:]
                self._chunks.appendleft(remaining)
                self.size_bytes += len(remaining)

    def read(self) -> bytes:
        return b"".join(self._chunks)


@dataclass
class AudioStats:
    chunks: int = 0
    bytes_received: int = 0
    input_samples: int = 0
    output_samples: int = 0
    last_rms: float = 0.0

    def as_dict(self, input_sample_rate: int) -> dict:
        return {
            "chunks": self.chunks,
            "bytes_received": self.bytes_received,
            "input_samples": self.input_samples,
            "audio_duration_ms": round(self.input_samples * 1000 / input_sample_rate),
            "normalized_samples": self.output_samples,
            "last_rms": round(self.last_rms, 6),
        }


class AudioNormalizer:
    def __init__(self, input_sample_rate: int, ring_buffer_seconds: int = 120) -> None:
        self.input_sample_rate = input_sample_rate
        self.output_sample_rate = 16000
        self.ring = AudioRingBuffer(ring_buffer_seconds * self.output_sample_rate * 2)
        self._resampler = (
            soxr.ResampleStream(input_sample_rate, self.output_sample_rate, 1, quality="HQ")
            if input_sample_rate != self.output_sample_rate
            else None
        )
        self.stats = AudioStats()
        self._flushed = False

    def process(self, payload: bytes) -> bytes:
        if self._flushed:
            raise AudioFormatError("Cannot append audio after the stream was flushed")
        if not payload or len(payload) % 2:
            raise AudioFormatError("PCM16 payload must be non-empty and contain whole samples")

        input_samples = np.frombuffer(payload, dtype="<i2")
        samples = input_samples.astype(np.float32) / 32768.0
        normalized = self._resampler.resample_chunk(samples) if self._resampler else samples
        pcm = (np.clip(normalized, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()

        self.stats.chunks += 1
        self.stats.bytes_received += len(payload)
        self.stats.input_samples += len(input_samples)
        self.stats.output_samples += len(normalized)
        self.stats.last_rms = float(np.sqrt(np.mean(np.square(samples), dtype=np.float64)))
        self.ring.append(pcm)
        return pcm

    def flush(self) -> bytes:
        if self._flushed:
            return b""
        self._flushed = True
        if not self._resampler:
            return b""
        normalized = self._resampler.resample_chunk(
            np.empty(0, dtype=np.float32), last=True
        )
        pcm = (np.clip(normalized, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        self.stats.output_samples += len(normalized)
        self.ring.append(pcm)
        return pcm
