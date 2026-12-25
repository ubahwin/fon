import asyncio

import httpx
import pytest

from fon_orchestrator.asr import ASRUnavailable, WhisperServer
from fon_orchestrator.config import Settings


def test_asr_timeout_marks_backend_unavailable_without_text_leak() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("test timeout", request=request)

    async def scenario() -> None:
        provider = WhisperServer(Settings(asr_enabled=True))
        provider._client = httpx.AsyncClient(
            base_url="http://127.0.0.1:8766", transport=httpx.MockTransport(handler)
        )
        provider.ready = True
        try:
            with pytest.raises(ASRUnavailable, match="ReadTimeout"):
                await provider.transcribe(b"\x00\x00" * 4000)
            assert provider.ready is False
        finally:
            await provider._client.aclose()

    asyncio.run(scenario())
