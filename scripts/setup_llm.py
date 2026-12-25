#!/usr/bin/env python3
"""Install llama.cpp and download the local instruct model used for alert cards."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
def data_directory() -> Path:
    configured = Path(os.getenv("FON_DATA_DIR", "data")).expanduser()
    return configured if configured.is_absolute() else ROOT / configured


MODELS = {
    "3b": {
        "file": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf",
        "title": "Qwen2.5 3B Instruct Q4_K_M (около 2 ГБ)",
        "min_size": 1_000_000_000,
    },
    "7b": {
        "file": "qwen2.5-7b-instruct-q4_k_m.gguf",
        "url": "https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        "title": "Qwen2.5 7B Instruct Q4_K_M (около 4,7 ГБ)",
        "min_size": 4_000_000_000,
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    configured = Path(os.getenv("FON_LLM_MODEL", "")).name
    default_model = next((key for key, spec in MODELS.items() if spec["file"] == configured), "7b")
    parser.add_argument("--model", choices=sorted(MODELS), default=default_model)
    choice = MODELS[parser.parse_args().model]
    model = data_directory() / "models" / choice["file"]

    if not shutil.which("llama-server"):
        brew = shutil.which("brew")
        if not brew:
            raise SystemExit("Установите Homebrew и выполните: brew install llama.cpp")
        print("Устанавливаю llama.cpp через Homebrew…")
        subprocess.run([brew, "install", "llama.cpp"], check=True)
    else:
        print("llama.cpp уже установлен.")

    if model.is_file() and model.stat().st_size > choice["min_size"]:
        print(f"LLM уже загружена: {model}")
        return

    model.parent.mkdir(parents=True, exist_ok=True)
    temporary = model.with_suffix(".gguf.download")
    print(f"Загружаю {choice['title']}…")
    try:
        with urllib.request.urlopen(choice["url"], timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        if temporary.stat().st_size < choice["min_size"]:
            raise RuntimeError("Загруженный файл LLM подозрительно мал")
        temporary.replace(model)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"LLM сохранена: {model}")
    if choice["file"] != MODELS["7b"]["file"]:
        print(f"Чтобы использовать её, добавьте в .env: FON_LLM_MODEL=data/models/{choice['file']}")


if __name__ == "__main__":
    main()
