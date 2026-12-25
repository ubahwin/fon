#!/usr/bin/env python3
"""Build a secret-free, versioned personal-alpha ZIP for macOS."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = '"__FON_AUTH_TOKEN__"'


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def copytree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "*.egg-info"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_local_token() -> str | None:
    env = ROOT / ".env"
    if not env.exists():
        return None
    for line in env.read_text(encoding="utf-8").splitlines():
        if line.startswith("FON_AUTH_TOKEN="):
            return line.split("=", 1)[1].strip()
    return None


def sanitize_extension(payload: Path, local_token: str | None) -> None:
    config = payload / "apps/extension/dist/shared/config.js"
    content = config.read_text(encoding="utf-8")
    sanitized, count = re.subn(
        r'(?m)^export const AUTH_TOKEN = .*;$',
        f'export const AUTH_TOKEN = {PLACEHOLDER};',
        content,
        count=1,
    )
    if count != 1:
        raise RuntimeError("Не удалось заменить токен в собранном расширении")
    config.write_text(sanitized, encoding="utf-8")
    forbidden_names = {".env", ".venv", "node_modules", "sessions", "models"}
    for path in payload.rglob("*"):
        if any(part in forbidden_names for part in path.parts):
            raise RuntimeError(f"Запрещённый компонент в релизе: {path.relative_to(payload)}")
        if path.is_file() and local_token and local_token.encode("utf-8") in path.read_bytes():
            raise RuntimeError(f"Локальный токен обнаружен в релизе: {path.relative_to(payload)}")


def create_file_manifest(bundle: Path) -> None:
    rows = []
    for path in sorted(bundle.rglob("*")):
        if path.is_file() and path.name != "manifest.sha256":
            rows.append(f"{sha256(path)}  {path.relative_to(bundle).as_posix()}")
    (bundle / "manifest.sha256").write_text("\n".join(rows) + "\n", encoding="utf-8")


def write_zip(bundle: Path, archive: Path) -> None:
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for path in sorted(bundle.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(bundle.parent).as_posix()
            info = zipfile.ZipInfo(relative, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            executable = path.name == "Install Fon.command" or path.as_posix().endswith("/Contents/MacOS/Fon")
            mode = 0o755 if executable else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            output.writestr(info, path.read_bytes())
    with zipfile.ZipFile(archive) as check:
        damaged = check.testzip()
        if damaged:
            raise RuntimeError(f"Повреждённый ZIP: {damaged}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "release")
    args = parser.parse_args()
    run(["python3", "scripts/version.py", "check"])
    if args.skip_tests:
        run(["npm", "run", "build"])
    else:
        run(["npm", "test"])
    version = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))["version"]
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    bundle = output_dir / f"Fon-{version}-macos"
    shutil.rmtree(bundle, ignore_errors=True)
    payload = bundle / "payload"
    payload.mkdir(parents=True)

    copytree(ROOT / "apps/extension/dist", payload / "apps/extension/dist")
    copytree(ROOT / "services/orchestrator/src", payload / "services/orchestrator/src")
    shutil.copy2(ROOT / "services/orchestrator/pyproject.toml", payload / "services/orchestrator/pyproject.toml")
    (payload / "scripts").mkdir()
    for name in ("run_service.py", "setup_asr.py", "setup_llm.py", "smoke_session.py"):
        shutil.copy2(ROOT / "scripts" / name, payload / "scripts" / name)
    sanitize_extension(payload, read_local_token())

    shutil.copy2(ROOT / "packaging/macos/Install Fon.command", bundle / "Install Fon.command")
    copytree(ROOT / "packaging/macos/installer", bundle / "installer")
    copytree(ROOT / "packaging/macos/launcher", bundle / "launcher")
    shutil.copy2(ROOT / "packaging/macos/INSTALL.md", bundle / "INSTALL.md")
    (bundle / "Install Fon.command").chmod(0o755)
    (bundle / "launcher/Fon.app/Contents/MacOS/Fon").chmod(0o755)
    (bundle / "VERSION").write_text(version + "\n", encoding="utf-8")
    metadata = {
        "product": "Fon",
        "version": version,
        "channel": "alpha",
        "platform": "macos",
        "protocol_version": 1,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "models": {
            "asr": "ggml-large-v3-turbo.bin",
            "llm": "qwen2.5-7b-instruct-q4_k_m.gguf",
            "bundled": False,
        },
    }
    (bundle / "release.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    create_file_manifest(bundle)
    archive = output_dir / f"Fon-{version}-macos.zip"
    archive.unlink(missing_ok=True)
    write_zip(bundle, archive)
    checksum = sha256(archive)
    checksum_path = archive.with_suffix(".zip.sha256")
    checksum_path.write_text(f"{checksum}  {archive.name}\n", encoding="utf-8")
    print(f"\nРелиз готов: {archive}")
    print(f"Размер: {archive.stat().st_size / 1024:.0f} КиБ")
    print(f"SHA-256: {checksum}")


if __name__ == "__main__":
    main()
