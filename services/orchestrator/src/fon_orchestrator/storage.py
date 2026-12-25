from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import wave

from .models import SessionStartPayload


TOPIC_LABELS = {"product", "backend", "iOS", "design", "unknown"}
MONTHS_RU = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


class SessionStorage:
    def __init__(
        self,
        root: Path,
        session_id: str,
        start: SessionStartPayload,
        debug_audio: bool,
        debug_limit_seconds: int,
    ) -> None:
        self.root = root
        self.session_id = session_id
        self.save_session = start.retention.save_transcript
        self.title = start.tab.title
        self.transcript_count = 0
        self.segments: list[dict] = []
        self.meeting_state: dict[str, Any] = {}
        self.started_at = datetime.now(timezone.utc)
        self.debug_limit_bytes = debug_limit_seconds * 16000 * 2
        self.debug_bytes_written = 0
        self.session_dir = root / "sessions" / session_id
        self._debug_file: wave.Wave_write | None = None

        if self.save_session:
            self.session_dir.mkdir(parents=True, exist_ok=False)
            metadata = start.model_dump(mode="json")
            metadata.pop("auth_token", None)
            metadata["started_at"] = self.started_at.isoformat()
            self._write_metadata(metadata)

        if debug_audio:
            debug_dir = root / "debug"
            debug_dir.mkdir(parents=True, exist_ok=True)
            self._debug_file = wave.open(str(debug_dir / f"{session_id}.wav"), "wb")
            self._debug_file.setnchannels(1)
            self._debug_file.setsampwidth(2)
            self._debug_file.setframerate(16000)

    def _write_metadata(self, metadata: dict[str, Any]) -> None:
        if not self.save_session:
            return
        temporary = self.session_dir / "session.json.tmp"
        temporary.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(self.session_dir / "session.json")

    @staticmethod
    def _timestamp(milliseconds: int) -> str:
        seconds = milliseconds // 1000
        return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"

    def _date_title(self) -> str:
        local = self.started_at.astimezone()
        return f"{local.day} {MONTHS_RU[local.month - 1]} {local.year}"

    def _write_atomic(self, name: str, content: str) -> None:
        temporary = self.session_dir / f"{name}.tmp"
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(self.session_dir / name)

    def _rewrite_jsonl(self) -> None:
        content = "".join(
            json.dumps(segment, ensure_ascii=False) + "\n" for segment in self.segments
        )
        self._write_atomic("transcript.jsonl", content)

    def _write_exports(self) -> None:
        if not self.save_session:
            return
        summary = str(self.meeting_state.get("meeting_summary") or "Недостаточно данных для краткой сводки.")
        decisions = [
            str(item) for item in self.meeting_state.get("decisions", []) if str(item).strip()
        ]
        questions = [
            str(item) for item in self.meeting_state.get("open_questions", []) if str(item).strip()
        ]
        decision_lines = decisions or ["Не зафиксированы."]
        question_lines = questions or ["Не зафиксированы."]
        transcript_lines = []
        for item in self.segments:
            topic = str(item.get("topic", "unknown"))
            if topic not in TOPIC_LABELS:
                topic = "unknown"
            transcript_lines.append(
                f"[{self._timestamp(item['start_ms'])}] [{topic}] {item['text']}"
            )

        title = f"{self.title} — {self._date_title()}"
        markdown = (
            f"# {title}\n\n"
            f"## Кратко\n{summary}\n\n"
            "## Решения\n" + "".join(f"- {item}\n" for item in decision_lines) + "\n"
            "## Открытые вопросы\n" + "".join(f"- {item}\n" for item in question_lines) + "\n"
            "## Транскрипт\n" + "\n".join(transcript_lines) + "\n"
        )
        text = (
            f"{title}\n\n"
            f"Кратко\n{summary}\n\n"
            "Решения\n" + "".join(f"- {item}\n" for item in decision_lines) + "\n"
            "Открытые вопросы\n" + "".join(f"- {item}\n" for item in question_lines) + "\n"
            "Транскрипт\n" + "\n".join(transcript_lines) + "\n"
        )
        self._write_atomic("transcript.md", markdown)
        self._write_atomic("transcript.txt", text)

    def append_transcript(self, segment: dict) -> None:
        if not self.save_session:
            return
        stored = dict(segment)
        stored.setdefault("topic", "unknown")
        self.segments.append(stored)
        with (self.session_dir / "transcript.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(stored, ensure_ascii=False) + "\n")
            output.flush()
        self.transcript_count += 1
        self._write_exports()

    def append_event(self, event_type: str, payload: dict) -> None:
        if not self.save_session:
            return
        event = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "payload": payload,
        }
        with (self.session_dir / "events.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False) + "\n")
            output.flush()

        if event_type != "meeting.state":
            return
        self.meeting_state = dict(payload)
        topics = {
            str(item.get("segment_id")): str(item.get("topic"))
            for item in payload.get("segment_topics", [])
            if isinstance(item, dict)
            and item.get("segment_id")
            and str(item.get("topic")) in TOPIC_LABELS
        }
        changed = False
        for segment in self.segments:
            topic = topics.get(str(segment.get("segment_id")))
            if topic in TOPIC_LABELS and segment.get("topic") != topic:
                segment["topic"] = topic
                changed = True
        if changed:
            self._rewrite_jsonl()
        self._write_exports()

    def append_debug_audio(self, pcm: bytes) -> None:
        if not self._debug_file:
            return
        remaining = self.debug_limit_bytes - self.debug_bytes_written
        if remaining <= 0:
            return
        chunk = pcm[:remaining]
        if len(chunk) % 2:
            chunk = chunk[:-1]
        self._debug_file.writeframesraw(chunk)
        self.debug_bytes_written += len(chunk)

    def finish(self, reason: str, stats: dict) -> None:
        if self.save_session:
            path = self.session_dir / "session.json"
            metadata = json.loads(path.read_text(encoding="utf-8"))
            metadata.update(
                {
                    "ended_at": datetime.now(timezone.utc).isoformat(),
                    "end_reason": reason,
                    "audio_stats": stats,
                    "transcript_segments": self.transcript_count,
                }
            )
            self._write_metadata(metadata)
        if self._debug_file:
            self._debug_file.close()
            self._debug_file = None
