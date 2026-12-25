#!/usr/bin/env python3
"""Install or upgrade the personal Fon alpha on macOS without replacing user data."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import socket
import subprocess
import sys

BOLD = "\033[1m"
GREEN = "\033[32m"
CYAN = "\033[36m"
YELLOW = "\033[33m"
RESET = "\033[0m"


def say(step: int, text: str) -> None:
    print(f"\n{BOLD}{CYAN}[{step}/5] {text}{RESET}", flush=True)


def run(command: list[str], cwd: Path | None = None) -> None:
    subprocess.run(command, cwd=cwd, check=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / "Library" / "Application Support" / "Fon")
    parser.add_argument("--applications", type=Path, default=Path.home() / "Applications")
    parser.add_argument("--skip-system-dependencies", action="store_true")
    parser.add_argument("--skip-running-check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--skip-python-dependencies", action="store_true")
    parser.add_argument("--skip-models", action="store_true")
    parser.add_argument("--skip-browser", action="store_true")
    return parser.parse_args()


def assert_not_running() -> None:
    try:
        with socket.create_connection(("127.0.0.1", 8765), timeout=0.25):
            pass
    except OSError:
        return
    raise RuntimeError("Фон сейчас запущен. Остановите сервис через Ctrl+C и повторите установку")


def write_environment(prefix: Path) -> str:
    env_path = prefix / ".env"
    if env_path.exists():
        values = dict(
            line.split("=", 1) for line in env_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#") and "=" in line
        )
        token = values.get("FON_AUTH_TOKEN", "")
        if not token:
            raise RuntimeError(f"В {env_path} отсутствует FON_AUTH_TOKEN; файл не перезаписан")
        print("Существующие настройки и локальный токен сохранены.")
        return token
    token = secrets.token_urlsafe(32)
    env_path.write_text(
        "FON_HOST=127.0.0.1\n"
        "FON_PORT=8765\n"
        f"FON_AUTH_TOKEN={token}\n"
        "FON_DATA_DIR=../data\n"
        "FON_DEBUG_AUDIO=0\n"
        "FON_DEBUG_AUDIO_LIMIT_SEC=60\n"
        "FON_ASR_ENABLED=1\n"
        "FON_ASR_MODEL=../data/models/ggml-large-v3-turbo.bin\n"
        "FON_LLM_ENABLED=1\n"
        "FON_LLM_MODEL=../data/models/qwen2.5-7b-instruct-q4_k_m.gguf\n",
        encoding="utf-8",
    )
    env_path.chmod(0o600)
    print("Создана новая приватная конфигурация; запись исходного аудио выключена.")
    return token


def configure_extension(app: Path, token: str) -> None:
    config = app / "apps" / "extension" / "dist" / "shared" / "config.js"
    content = config.read_text(encoding="utf-8")
    placeholder = '"__FON_AUTH_TOKEN__"'
    if placeholder not in content:
        raise RuntimeError("Сборка расширения не содержит безопасный placeholder токена")
    config.write_text(content.replace(placeholder, json.dumps(token), 1), encoding="utf-8")
    config.chmod(0o600)


def install_payload(payload: Path, prefix: Path) -> Path:
    target = prefix / "app"
    temporary = prefix / ".app-new"
    previous = prefix / ".app-previous"
    shutil.rmtree(temporary, ignore_errors=True)
    shutil.rmtree(previous, ignore_errors=True)
    shutil.copytree(payload, temporary)
    if target.exists():
        target.replace(previous)
    temporary.replace(target)
    shutil.rmtree(previous, ignore_errors=True)
    return target


def install_launcher(source: Path, applications: Path, version: str) -> None:
    applications.mkdir(parents=True, exist_ok=True)
    target = applications / "Fon.app"
    temporary = applications / ".Fon-new.app"
    shutil.rmtree(temporary, ignore_errors=True)
    shutil.copytree(source, temporary)
    plist = temporary / "Contents" / "Info.plist"
    plist.write_text(plist.read_text(encoding="utf-8").replace("@FON_VERSION@", version), encoding="utf-8")
    executable = temporary / "Contents" / "MacOS" / "Fon"
    executable.chmod(0o755)
    shutil.rmtree(target, ignore_errors=True)
    temporary.replace(target)


def open_extension_install(app: Path) -> None:
    extension = app / "apps" / "extension" / "dist"
    subprocess.run(["open", str(extension)], check=False)
    for browser in ("Dia", "Google Chrome"):
        if Path(f"/Applications/{browser}.app").exists() or Path.home().joinpath("Applications", f"{browser}.app").exists():
            subprocess.run(["open", "-a", browser, "chrome://extensions"], check=False)
            print(f"Открыта страница расширений в {browser}.")
            return
    print(f"Откройте chrome://extensions в Dia или Chrome и выберите папку:\n{extension}")


def main() -> None:
    args = parse_args()
    if platform.system() != "Darwin":
        raise RuntimeError("Этот установщик предназначен только для macOS")
    source = Path(__file__).resolve().parents[1]
    metadata = json.loads((source / "release.json").read_text(encoding="utf-8"))
    version = metadata["version"]
    prefix = args.prefix.expanduser().resolve()
    applications = args.applications.expanduser().resolve()
    print(f"{BOLD}Фон {version} · установка локального ассистента{RESET}")
    print(f"Папка данных: {prefix}")

    say(1, "Проверяю macOS и зависимости")
    if not args.skip_running_check:
        assert_not_running()
    if not args.skip_system_dependencies:
        brew = shutil.which("brew")
        if not brew:
            raise RuntimeError("Нужен Homebrew. Установите его с https://brew.sh и повторите установку")
        run([brew, "install", "whisper.cpp", "llama.cpp"])
    else:
        print("Системные зависимости пропущены флагом тестовой установки.")

    say(2, "Устанавливаю код и Fon.app без удаления настроек")
    prefix.mkdir(parents=True, exist_ok=True)
    app = install_payload(source / "payload", prefix)
    token = write_environment(prefix)
    configure_extension(app, token)
    install_launcher(source / "launcher" / "Fon.app", applications, version)
    print(f"Приложение: {applications / 'Fon.app'}")
    for raw_line in (prefix / ".env").read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

    say(3, "Создаю изолированное Python-окружение")
    python = prefix / ".venv" / "bin" / "python"
    if not python.exists():
        run([sys.executable, "-m", "venv", str(prefix / ".venv")])
    if not args.skip_python_dependencies:
        run([str(python), "-m", "pip", "install", "--disable-pip-version-check", str(app / "services" / "orchestrator")])

    say(4, "Подготавливаю локальные модели")
    if args.skip_models:
        print("Загрузка моделей пропущена. Для рабочей установки не используйте --skip-models.")
    else:
        if shutil.disk_usage(prefix).free < 8 * 1024**3:
            raise RuntimeError("Для моделей и временных файлов нужно не меньше 8 ГБ свободного места")
        run([str(python), str(app / "scripts" / "setup_asr.py")], cwd=app)
        run([str(python), str(app / "scripts" / "setup_llm.py")], cwd=app)

    say(5, "Открываю установку расширения")
    if not args.skip_browser:
        open_extension_install(app)
        subprocess.run(["open", "-R", str(applications / "Fon.app")], check=False)
    extension = app / "apps" / "extension" / "dist"
    print(f"\n{BOLD}{GREEN}Фон {version} установлен.{RESET}")
    print("Остался один шаг в браузере: Developer Mode → Load unpacked → папка dist.")
    print(f"Папка расширения: {extension}")
    print("Для запуска локального сервиса откройте Fon.app в папке «Программы».")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"\n{YELLOW}Установка не завершена: {error}{RESET}", file=sys.stderr)
        raise SystemExit(1) from error
