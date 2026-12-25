#!/usr/bin/env python3
"""Install whisper.cpp and download a multilingual GGML model without replacing other models."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    "small": ("ggml-small.bin", 465, 100_000_000),
    "turbo": ("ggml-large-v3-turbo.bin", 1500, 1_000_000_000),
    "large": ("ggml-large-v3.bin", 2900, 2_000_000_000),
}


def data_directory() -> Path:
    configured = Path(os.getenv("FON_DATA_DIR", "data")).expanduser()
    return configured if configured.is_absolute() else ROOT / configured


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, default="turbo")
    args = parser.parse_args()
    filename, approximate_mib, minimum_bytes = MODELS[args.model]
    model = data_directory() / "models" / filename
    model_url = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{filename}"

    if not shutil.which("whisper-server"):
        brew = shutil.which("brew")
        if not brew:
            raise SystemExit("Установите Homebrew и выполните: brew install whisper.cpp")
        print("Устанавливаю whisper.cpp через Homebrew…")
        subprocess.run([brew, "install", "whisper.cpp"], check=True)
    else:
        print("whisper.cpp уже установлен.")

    if model.is_file() and model.stat().st_size > minimum_bytes:
        print(f"Модель уже загружена: {model}")
        return

    model.parent.mkdir(parents=True, exist_ok=True)
    temporary = model.with_suffix(".bin.download")
    print(f"Загружаю Whisper {args.model} (около {approximate_mib} МиБ)…", flush=True)
    try:
        with urllib.request.urlopen(model_url, timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        if temporary.stat().st_size < minimum_bytes:
            raise RuntimeError("Загруженный файл модели подозрительно мал")
        temporary.replace(model)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"Модель сохранена: {model}")


if __name__ == "__main__":
    main()
