import logging

from fon_orchestrator.__main__ import main


def test_ctrl_c_is_a_clean_shutdown(monkeypatch, caplog) -> None:
    monkeypatch.setenv("FON_AUTH_TOKEN", "test-local-token-123456")

    def interrupt_immediately(*args, **kwargs) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("fon_orchestrator.__main__.uvicorn.run", interrupt_immediately)
    with caplog.at_level(logging.INFO, logger="fon.orchestrator"):
        main()

    assert "Сервис остановлен пользователем" in caplog.text
