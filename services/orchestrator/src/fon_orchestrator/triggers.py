from __future__ import annotations

import re
import unicodedata


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).lower().replace("ё", "е")
    value = re.sub(r"[\u2010-\u2015_-]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def find_trigger_details(text: str, strong: list[str], domain: list[str]) -> dict | None:
    normalized_text = normalize_text(text)
    for kind, phrases in (("strong", strong), ("domain", domain)):
        for phrase in phrases:
            normalized_phrase = normalize_text(phrase)
            if not normalized_phrase:
                continue
            pattern = rf"(?<![\w]){re.escape(normalized_phrase)}(?![\w])"
            match = re.search(pattern, normalized_text, flags=re.UNICODE)
            if match:
                return {
                    "kind": kind,
                    "matched_text": phrase,
                    "match_start": match.start(),
                    "normalized_length": len(normalized_text),
                }
    return None


def find_trigger(text: str, strong: list[str], domain: list[str]) -> dict | None:
    details = find_trigger_details(text, strong, domain)
    if not details:
        return None
    return {"kind": details["kind"], "matched_text": details["matched_text"]}
