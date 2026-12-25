import numpy as np
import pytest

from fon_orchestrator.audio import AudioFormatError, AudioNormalizer, AudioRingBuffer


def test_ring_buffer_keeps_only_latest_bytes() -> None:
    ring = AudioRingBuffer(max_bytes=5)
    ring.append(b"abc")
    ring.append(b"defg")
    assert ring.read() == b"cdefg"
    assert ring.size_bytes == 5


def test_ring_buffer_accepts_chunk_larger_than_capacity() -> None:
    ring = AudioRingBuffer(max_bytes=3)
    ring.append(b"abcdef")
    assert ring.read() == b"def"


def test_normalizer_converts_48khz_pcm_to_16khz() -> None:
    normalizer = AudioNormalizer(input_sample_rate=48000)
    time = np.arange(12000, dtype=np.float32) / 48000
    samples = (np.sin(2 * np.pi * 440 * time) * 12000).astype("<i2")
    first = normalizer.process(samples.tobytes())
    second = normalizer.process(samples.tobytes())
    tail = normalizer.flush()
    output = first + second + tail

    assert abs(len(output) // 2 - 8000) <= 64
    assert normalizer.stats.chunks == 2
    assert normalizer.stats.as_dict(48000)["audio_duration_ms"] == 500
    assert normalizer.stats.last_rms > 0
    assert normalizer.ring.size_bytes == len(output)


def test_normalizer_rejects_partial_pcm_sample() -> None:
    normalizer = AudioNormalizer(input_sample_rate=48000)
    with pytest.raises(AudioFormatError):
        normalizer.process(b"\x00")
