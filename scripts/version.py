#!/usr/bin/env python3
"""Check or synchronise the Fon semantic version across all shipped components."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def version_from_package(path: Path) -> str:
    return json.loads(path.read_text(encoding="utf-8"))["version"]


def versions() -> dict[str, str]:
    pyproject = (ROOT / "services/orchestrator/pyproject.toml").read_text(encoding="utf-8")
    init = (ROOT / "services/orchestrator/src/fon_orchestrator/__init__.py").read_text(encoding="utf-8")
    result = {
        "package.json": version_from_package(ROOT / "package.json"),
        "apps/extension/package.json": version_from_package(ROOT / "apps/extension/package.json"),
        "apps/extension/manifest.json": version_from_package(ROOT / "apps/extension/manifest.json"),
        "services/orchestrator/pyproject.toml": re.search(r'(?m)^version = "([^"]+)"$', pyproject).group(1),
        "fon_orchestrator/__init__.py": re.search(r'__version__ = "([^"]+)"', init).group(1),
    }
    for page, pattern in (
        ("popup", r'<span class="version">v([^<]+)</span>'),
        ("details", r"<footer>v([^<]+)</footer>"),
    ):
        html = (ROOT / f"apps/extension/src/{page}/index.html").read_text(encoding="utf-8")
        result[f"{page}/index.html"] = re.search(pattern, html).group(1)
    return result


def write_json(path: Path, value: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def set_version(value: str) -> None:
    if not SEMVER.fullmatch(value):
        raise SystemExit("Используйте числовой SemVer вида 0.2.0; канал alpha указывается в release metadata")
    for relative in ("package.json", "apps/extension/package.json", "apps/extension/manifest.json"):
        write_json(ROOT / relative, value)
    lock_path = ROOT / "apps/extension/package-lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    lock["version"] = value
    lock["packages"][""]["version"] = value
    lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for relative, pattern, replacement in (
        ("services/orchestrator/pyproject.toml", r'(?m)^version = "[^"]+"$', f'version = "{value}"'),
        ("services/orchestrator/src/fon_orchestrator/__init__.py", r'__version__ = "[^"]+"', f'__version__ = "{value}"'),
        ("apps/extension/src/popup/index.html", r'<span class="version">v[^<]+</span>', f'<span class="version">v{value}</span>'),
        ("apps/extension/src/details/index.html", r"<footer>v[^<]+</footer>", f"<footer>v{value}</footer>"),
    ):
        path = ROOT / relative
        content, count = re.subn(pattern, replacement, path.read_text(encoding="utf-8"), count=1)
        if count != 1:
            raise SystemExit(f"Не удалось обновить версию в {relative}")
        path.write_text(content, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("current", "check", "set"))
    parser.add_argument("value", nargs="?")
    args = parser.parse_args()
    current = version_from_package(ROOT / "package.json")
    if args.command == "current":
        print(current)
        return
    if args.command == "set":
        if not args.value:
            raise SystemExit("Укажите версию: python3 scripts/version.py set 0.2.0")
        set_version(args.value)
        print(f"Версия синхронизирована: {args.value}")
        return
    mismatches = {path: value for path, value in versions().items() if value != current}
    if mismatches:
        for path, value in mismatches.items():
            print(f"{path}: {value}, ожидается {current}", file=sys.stderr)
        raise SystemExit("Версии не синхронизированы")
    print(f"Все компоненты имеют версию {current}")


if __name__ == "__main__":
    main()
