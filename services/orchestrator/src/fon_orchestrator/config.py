from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import ipaddress
import os


@dataclass(frozen=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8765
    auth_token: str = ""
    data_dir: Path = Path("data")
    debug_audio: bool = False
    debug_audio_limit_sec: int = 60
    max_binary_message_bytes: int = 1024 * 1024
    max_text_message_bytes: int = 64 * 1024
    ring_buffer_seconds: int = 120
    asr_enabled: bool = False
    asr_binary: str = "whisper-server"
    asr_model: Path = Path("data/models/ggml-large-v3-turbo.bin")
    asr_host: str = "127.0.0.1"
    asr_port: int = 8766
    asr_language: str = "ru"
    asr_threads: int = 4
    asr_timeout_sec: float = 45
    asr_queue_size: int = 6
    llm_enabled: bool = False
    llm_binary: str = "llama-server"
    llm_model: Path = Path("data/models/qwen2.5-7b-instruct-q4_k_m.gguf")
    llm_port: int = 8767
    llm_threads: int = 4
    llm_timeout_sec: float = 25
    llm_context_size: int = 8192
    llm_max_tokens: int = 500
    asr_partial_interval_ms: int = 2000
    vad_threshold: float = 0.012
    vad_min_speech_ms: int = 300
    vad_silence_ms: int = 800
    vad_max_segment_ms: int = 8000
    vad_overlap_ms: int = 750
    vad_pre_roll_ms: int = 250

    def __post_init__(self) -> None:
        if not self._is_loopback(self.host):
            raise ValueError("Fon must bind to a loopback address, not a public interface")
        if not 1 <= self.port <= 65535:
            raise ValueError("Invalid port")
        if self.debug_audio_limit_sec < 1:
            raise ValueError("Debug audio limit must be positive")
        if self.max_binary_message_bytes < 1 or self.max_text_message_bytes < 1024:
            raise ValueError("Message limits must be positive")
        if self.ring_buffer_seconds < 1:
            raise ValueError("Ring buffer must be positive")
        if self.asr_queue_size < 1 or self.asr_timeout_sec < 1:
            raise ValueError("ASR queue and timeout must be positive")
        if not 1 <= self.llm_port <= 65535:
            raise ValueError("Invalid LLM port")
        if self.llm_timeout_sec < 1 or self.llm_context_size < 2048 or self.llm_max_tokens < 64:
            raise ValueError("Invalid LLM timeout, context or token limit")
        if self.vad_max_segment_ms <= self.vad_overlap_ms:
            raise ValueError("ASR segment length must exceed overlap")

    @staticmethod
    def _is_loopback(host: str) -> bool:
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            host=os.getenv("FON_HOST", "127.0.0.1"),
            port=int(os.getenv("FON_PORT", "8765")),
            auth_token=os.getenv("FON_AUTH_TOKEN", ""),
            data_dir=Path(os.getenv("FON_DATA_DIR", "data")),
            debug_audio=os.getenv("FON_DEBUG_AUDIO", "0") == "1",
            debug_audio_limit_sec=int(os.getenv("FON_DEBUG_AUDIO_LIMIT_SEC", "60")),
            asr_enabled=os.getenv("FON_ASR_ENABLED", "1") == "1",
            asr_binary=os.getenv("FON_ASR_BINARY", "whisper-server"),
            asr_model=Path(os.getenv("FON_ASR_MODEL", "data/models/ggml-large-v3-turbo.bin")),
            asr_port=int(os.getenv("FON_ASR_PORT", "8766")),
            asr_language=os.getenv("FON_ASR_LANGUAGE", "ru"),
            asr_threads=int(os.getenv("FON_ASR_THREADS", "4")),
            asr_timeout_sec=float(os.getenv("FON_ASR_TIMEOUT_SEC", "45")),
            asr_queue_size=int(os.getenv("FON_ASR_QUEUE_SIZE", "6")),
            llm_enabled=os.getenv("FON_LLM_ENABLED", "1") == "1",
            llm_binary=os.getenv("FON_LLM_BINARY", "llama-server"),
            llm_model=Path(os.getenv(
                "FON_LLM_MODEL", "data/models/qwen2.5-7b-instruct-q4_k_m.gguf"
            )),
            llm_port=int(os.getenv("FON_LLM_PORT", "8767")),
            llm_threads=int(os.getenv("FON_LLM_THREADS", "4")),
            llm_timeout_sec=float(os.getenv("FON_LLM_TIMEOUT_SEC", "25")),
            llm_context_size=int(os.getenv("FON_LLM_CONTEXT_SIZE", "8192")),
            llm_max_tokens=int(os.getenv("FON_LLM_MAX_TOKENS", "500")),
            vad_threshold=float(os.getenv("FON_VAD_THRESHOLD", "0.012")),
        )
