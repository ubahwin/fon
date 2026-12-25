from fon_orchestrator.triggers import find_trigger, normalize_text


def test_normalizes_russian_and_technical_text() -> None:
    assert normalize_text("  Ванёк,  что с iOS-клиентом? ") == "ванек, что с ios клиентом?"


def test_strong_trigger_has_priority() -> None:
    result = find_trigger(
        "Вань, подсвети iOS",
        strong=["Ваня", "Вань", "Вдовин"],
        domain=["iOS"],
    )
    assert result == {"kind": "strong", "matched_text": "Вань"}


def test_all_supported_name_forms_match_as_separate_words() -> None:
    forms = ["Ваня", "Вань", "Ванёк", "Вонёк", "Ване", "Ваню", "Вдовин"]
    for form in forms:
        assert find_trigger(f"Алло, {form.lower()}, ты здесь?", strong=forms, domain=[]) == {
            "kind": "strong",
            "matched_text": form,
        }


def test_domain_trigger_supports_asr_variant() -> None:
    result = find_trigger("А что у нас на айос?", strong=["Ваня"], domain=["iOS", "айос"])
    assert result == {"kind": "domain", "matched_text": "айос"}


def test_trigger_does_not_match_inside_another_word() -> None:
    assert find_trigger("Аваня не использовался", strong=["Ваня"], domain=[]) is None
    assert find_trigger("Слово bios не триггер", strong=[], domain=["iOS"]) is None
