from __future__ import annotations

import logging

import uvicorn

from .app import create_app
from .config import Settings


def main() -> None:
    settings = Settings.from_env()
    if len(settings.auth_token) < 16:
        raise SystemExit("Задайте FON_AUTH_TOKEN в .env или выполните npm run setup")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        uvicorn.run(
            create_app(settings),
            host=settings.host,
            port=settings.port,
            log_level="info",
            ws_ping_interval=20,
            ws_ping_timeout=20,
        )
    except KeyboardInterrupt:
        logging.getLogger("fon.orchestrator").info("Сервис остановлен пользователем")


if __name__ == "__main__":
    main()
