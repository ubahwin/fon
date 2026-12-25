from __future__ import annotations

import asyncio
import io
import logging
from pathlib import Path
import shutil
import subprocess
import time
import wave

import httpx

from .config import Settings

logger = logging.getLogger("fon.asr")


class ASRUnavailable(RuntimeError):
    pass


class DisabledASR:
    ready = False

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def transcribe(self, pcm: bytes) -> str:
        raise ASRUnavailable("ASR отключён")


class WhisperServer:
    """One persistent whisper.cpp server; inference requests never reload the model."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ready = False
        self._process: subprocess.Popen | None = None
        self._client: httpx.AsyncClient | None = None
        self._log_file = None
        self._lock = asyncio.Lock()
        self._base_url = f"http://127.0.0.1:{settings.asr_port}"

    async def start(self) -> None:
        if not self.settings.asr_enabled:
            return
        executable = shutil.which(self.settings.asr_binary)
        model = Path(self.settings.asr_model).expanduser().resolve()
        if not executable or not model.is_file():
            logger.warning(
                "ASR недоступен: нужны %s и модель %s. Аудиозахват продолжит работать.",
                self.settings.asr_binary,
                model,
            )
            return

        log_path = Path(self.settings.data_dir) / "logs"
        log_path.mkdir(parents=True, exist_ok=True)
        self._log_file = (log_path / "whisper-server.log").open("a", encoding="utf-8")
        command = [
            executable,
            "--host", "127.0.0.1",
            "--port", str(self.settings.asr_port),
            "--model", str(model),
            "--language", self.settings.asr_language,
            "--threads", str(self.settings.asr_threads),
            "--max-context", "0",
            "--suppress-nst",
        ]
        self._process = subprocess.Popen(command, stdout=self._log_file, stderr=subprocess.STDOUT)
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=self.settings.asr_timeout_sec)
        logger.info("Загружаю Whisper, модель %s: %s", model.name, model)

        for _ in range(100):
            if self._process.poll() is not None:
                logger.error("whisper-server завершился при запуске; см. %s", log_path / "whisper-server.log")
                await self.stop()
                return
            try:
                response = await self._client.get("/health")
                if response.status_code == 200:
                    self.ready = True
                    logger.info("Whisper готов: %s, Metal включён по умолчанию", self._base_url)
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
        logger.error("Whisper не стал готов за 10 секунд")
        await self.stop()

    async def stop(self) -> None:
        self.ready = False
        if self._client:
            await self._client.aclose()
            self._client = None
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                await asyncio.wait_for(asyncio.to_thread(self._process.wait), timeout=3)
            except asyncio.TimeoutError:
                self._process.kill()
                await asyncio.to_thread(self._process.wait)
        self._process = None
        if self._log_file:
            self._log_file.close()
            self._log_file = None

    async def transcribe(self, pcm: bytes) -> str:
        if not self.ready or not self._client:
            raise ASRUnavailable("Локальный Whisper не готов")
        wav = io.BytesIO()
        with wave.open(wav, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(pcm)

        async with self._lock:
            started = time.monotonic()
            try:
                response = await self._client.post(
                    "/inference",
                    files={"file": ("segment.wav", wav.getvalue(), "audio/wav")},
                    data={
                        "response_format": "json",
                        "temperature": "0.0",
                        "temperature_inc": "0.0",
                    },
                )
                response.raise_for_status()
                result = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                self.ready = False
                raise ASRUnavailable(f"Ошибка whisper-server: {type(exc).__name__}") from exc
            elapsed_ms = round((time.monotonic() - started) * 1000)
            text = str(result.get("text", "")).strip()
            logger.info("Whisper: %d мс, символов=%d", elapsed_ms, len(text))
            return text
