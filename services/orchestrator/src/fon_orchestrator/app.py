from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import logging
import shutil
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Response, WebSocket
from fastapi.responses import FileResponse
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from . import __version__
from .asr import DisabledASR, WhisperServer
from .audio import AudioFormatError
from .config import Settings
from .events import NIL_SESSION, make_event
from .llm import DisabledLLM, LlamaServer
from .models import Envelope, SessionStartPayload
from .session import ActiveSession

logger = logging.getLogger("fon.orchestrator")


def create_app(settings: Settings, asr_backend=None, llm_backend=None) -> FastAPI:
    backend = asr_backend or (WhisperServer(settings) if settings.asr_enabled else DisabledASR())
    llm = llm_backend or (LlamaServer(settings) if settings.llm_enabled else DisabledLLM())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.gather(backend.start(), llm.start())
        app.state.asr_backend = backend
        app.state.llm_backend = llm
        try:
            yield
        finally:
            active: ActiveSession | None = app.state.active_session
            if active:
                await active.finish("service_shutdown")
                app.state.active_session = None
            await asyncio.gather(backend.stop(), llm.stop())

    app = FastAPI(title="Fon local orchestrator", version=__version__, lifespan=lifespan)
    app.state.active_session = None
    app.state.asr_backend = backend
    app.state.llm_backend = llm

    @app.get("/health")
    async def health() -> dict:
        active: ActiveSession | None = app.state.active_session
        return {
            "status": "ok",
            "service": "fon-orchestrator",
            "version": __version__,
            "active_session": active is not None,
            "asr_ready": bool(backend.ready),
            "llm_ready": bool(llm.ready),
            "capabilities": [
                "tab_audio_pcm", "sessions", "local_metadata", "debug_wav", "transcript", "llm_alerts"
            ],
        }

    async def send_error(
        websocket: WebSocket,
        session_id: UUID,
        code: str,
        message: str,
        recoverable: bool,
    ) -> None:
        await websocket.send_json(
            make_event(
                "session.error",
                session_id,
                {"code": code, "message": message, "recoverable": recoverable},
            )
        )

    @app.get("/sessions/{session_id}/transcript")
    async def export_transcript(
        session_id: UUID,
        format: str = "md",
        x_fon_token: str = Header(default=""),
    ) -> FileResponse:
        if not hmac.compare_digest(x_fon_token, settings.auth_token):
            raise HTTPException(status_code=401, detail="Неверный локальный токен")
        if format not in ("md", "txt"):
            raise HTTPException(status_code=400, detail="Поддерживаются только md и txt")
        path = settings.data_dir / "sessions" / str(session_id) / f"transcript.{format}"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Транскрипт ещё не создан или сохранение отключено")
        return FileResponse(
            path,
            media_type="text/markdown; charset=utf-8" if format == "md" else "text/plain; charset=utf-8",
            filename=f"fon-{session_id}.{format}",
        )

    @app.delete("/sessions/{session_id}", status_code=204)
    async def delete_session(
        session_id: UUID,
        x_fon_token: str = Header(default=""),
    ) -> Response:
        if not hmac.compare_digest(x_fon_token, settings.auth_token):
            raise HTTPException(status_code=401, detail="Неверный локальный токен")
        active: ActiveSession | None = app.state.active_session
        if active and active.session_id == str(session_id):
            raise HTTPException(status_code=409, detail="Сначала остановите активную сессию")
        session_dir = settings.data_dir / "sessions" / str(session_id)
        if not session_dir.is_dir():
            raise HTTPException(status_code=404, detail="Сессия не найдена")
        shutil.rmtree(session_dir)
        (settings.data_dir / "debug" / f"{session_id}.wav").unlink(missing_ok=True)
        logger.info("Данные сессии %s удалены по запросу пользователя", session_id)
        return Response(status_code=204)

    @app.websocket("/v1/session")
    async def session_socket(websocket: WebSocket) -> None:
        origin = websocket.headers.get("origin", "")
        if not origin.startswith("chrome-extension://"):
            await websocket.close(code=1008, reason="Extension origin required")
            return

        await websocket.accept()
        session: ActiveSession | None = None
        session_id = NIL_SESSION

        try:
            first = await asyncio.wait_for(websocket.receive(), timeout=10)
            if first.get("type") == "websocket.disconnect" or first.get("text") is None:
                await websocket.close(code=1002, reason="Expected session.start")
                return
            if len(first["text"].encode("utf-8")) > settings.max_text_message_bytes:
                raise ValueError("Text message exceeds the configured limit")

            envelope = Envelope.model_validate_json(first["text"])
            session_id = envelope.session_id
            if envelope.type != "session.start":
                raise ValueError("The first message must be session.start")
            start = SessionStartPayload.model_validate(envelope.payload)

            if not hmac.compare_digest(start.auth_token, settings.auth_token):
                await send_error(
                    websocket, session_id, "AUTH_FAILED", "Локальный токен не совпадает", False
                )
                await websocket.close(code=1008)
                return

            if app.state.active_session is not None:
                await send_error(
                    websocket,
                    session_id,
                    "SESSION_ALREADY_ACTIVE",
                    "Другая вкладка уже прослушивается",
                    True,
                )
                await websocket.close(code=1008)
                return

            async def emit_session_event(event_type: str, payload: dict) -> None:
                try:
                    await websocket.send_json(make_event(event_type, session_id, payload))
                except RuntimeError:
                    logger.info("Событие %s не доставлено: сокет уже закрыт", event_type)

            session = ActiveSession(
                str(session_id), start, settings, backend=backend, llm_backend=llm, emit=emit_session_event
            )
            app.state.active_session = session
            await session.start_worker()
            await websocket.send_json(
                make_event(
                    "session.accepted",
                    session_id,
                    {
                        "asr_ready": session.asr_ready,
                        "llm_ready": bool(llm.ready),
                        "asr_model": settings.asr_model.name if session.asr_ready else None,
                        "audio_input_sample_rate": start.audio.sample_rate,
                        "capabilities": ["pcm_capture", "session_stats", "local_metadata"],
                    },
                )
            )
            logger.info(
                "Сессия %s: запущена (%s), вход %d Гц; ожидаю PCM",
                session_id,
                start.tab.title,
                start.audio.sample_rate,
            )

            while True:
                message = await websocket.receive()
                message_type = message.get("type")
                if message_type == "websocket.disconnect":
                    break

                if message.get("bytes") is not None:
                    stats = await session.accept_audio(
                        message["bytes"], settings.max_binary_message_bytes
                    )
                    if stats is not None:
                        logger.info(
                            "Сессия %s: PCM кадров=%d, длительность=%.2f с, "
                            "получено=%.1f КиБ, RMS=%.6f",
                            session_id,
                            stats["chunks"],
                            stats["audio_duration_ms"] / 1000,
                            stats["bytes_received"] / 1024,
                            stats["last_rms"],
                        )
                        await websocket.send_json(
                            make_event("session.stats", session_id, stats)
                        )
                    continue

                if message.get("text") is None:
                    continue
                if len(message["text"].encode("utf-8")) > settings.max_text_message_bytes:
                    raise ValueError("Text message exceeds the configured limit")
                command = Envelope.model_validate_json(message["text"])
                if command.session_id != session_id:
                    raise ValueError("Command session does not match the socket session")

                if command.type == "session.stop":
                    reason = str(command.payload.get("reason", "user_stop"))[:128]
                    await session.finish(reason)
                    await websocket.send_json(
                        make_event(
                            "session.ended",
                            session_id,
                            {"reason": reason, "stats": session.stats()},
                        )
                    )
                    app.state.active_session = None
                    logger.info(
                        "Сессия %s: остановлена (%s), кадров=%d, длительность=%.2f с",
                        session_id,
                        reason,
                        session.normalizer.stats.chunks,
                        session.stats()["audio_duration_ms"] / 1000,
                    )
                    await websocket.close(code=1000)
                    return

                if command.type in ("episode.extend", "episode.dismiss", "topic.mute"):
                    episode_id = str(command.payload.get("episode_id", ""))
                    accepted_command = await session.handle_episode_command(command.type, episode_id)
                    command_payload = {
                        "episode_id": episode_id,
                        "command": command.type,
                        "ok": accepted_command,
                    }
                    session.storage.append_event("episode.command", command_payload)
                    logger.info(
                        "Сессия %s: %s для %s — %s",
                        session_id, command.type, episode_id,
                        "принято" if accepted_command else "отклонено",
                    )
                    await websocket.send_json(make_event("episode.ack", session_id, command_payload))
                    continue

                if command.type == "session.ping":
                    await websocket.send_json(make_event("session.pong", session_id, {}))
                    continue

                await send_error(
                    websocket,
                    session_id,
                    "UNKNOWN_MESSAGE",
                    "Неизвестный тип сообщения",
                    True,
                )

        except asyncio.TimeoutError:
            await send_error(
                websocket, session_id, "START_TIMEOUT", "Не получен session.start", False
            )
            await websocket.close(code=1008)
        except AudioFormatError:
            await send_error(
                websocket,
                session_id,
                "BAD_AUDIO_FORMAT",
                "Некорректный PCM16-фрагмент",
                False,
            )
            await websocket.close(code=1007)
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Invalid session message: %s", type(exc).__name__)
            await send_error(
                websocket, session_id, "BAD_MESSAGE", "Некорректное сообщение протокола", False
            )
            await websocket.close(code=1007)
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("Session failed")
            try:
                await send_error(
                    websocket,
                    session_id,
                    "INTERNAL_ERROR",
                    "Внутренняя ошибка локального сервиса",
                    False,
                )
                await websocket.close(code=1011)
            except RuntimeError:
                pass
        finally:
            if session is not None:
                if session.state == "listening":
                    logger.info(
                        "Сессия %s: соединение закрыто, кадров=%d, длительность=%.2f с",
                        session_id,
                        session.normalizer.stats.chunks,
                        session.stats()["audio_duration_ms"] / 1000,
                    )
                await session.finish("transport_lost" if session.state == "listening" else "stopped")
            if app.state.active_session is session:
                app.state.active_session = None

    return app
