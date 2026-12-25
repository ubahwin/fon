from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID, uuid4


NIL_SESSION = UUID(int=0)


def make_event(event_type: str, session_id: UUID, payload: dict) -> dict:
    return {
        "v": 1,
        "type": event_type,
        "session_id": str(session_id),
        "event_id": str(uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
