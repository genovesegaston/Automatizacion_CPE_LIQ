from afip_arca_sync.common.text_utils import (
    deep_find_first,
    first_available,
    normalize_comparable,
    normalize_date,
    normalize_key,
    normalize_number,
    normalize_text,
    remove_heavy_fields,
    to_raw_json,
)


def test_normalize_key_strips_trailing_dot_zero():
    assert normalize_key(30708762233.0) == "30708762233"


def test_normalize_key_none_is_empty_string():
    assert normalize_key(None) == ""


def test_normalize_text_strips_whitespace():
    assert normalize_text("  hola  ") == "hola"
    assert normalize_text(None) == ""


def test_normalize_number_treats_literal_none_as_empty():
    assert normalize_number("None") == ""
    assert normalize_number(123) == "123"


def test_normalize_date_empty_and_none_variants():
    assert normalize_date(None) == ""
    assert normalize_date("none") == ""
    assert normalize_date("2026-05-21") == "2026-05-21"


def test_first_available_returns_first_non_empty():
    row = {"a": "", "b": None, "c": "valor"}
    assert first_available(row, ["a", "b", "c"]) == "valor"


def test_first_available_returns_default_when_nothing_found():
    assert first_available({}, ["a", "b"], default="fallback") == "fallback"


def test_deep_find_first_searches_nested_structures():
    data = {"nivel1": {"nivel2": [{"cosecha": "2025/2026"}]}}
    assert deep_find_first(data, ["cosecha"]) == "2025/2026"


def test_deep_find_first_returns_none_when_missing():
    assert deep_find_first({"a": {"b": 1}}, ["cosecha"]) is None


def test_remove_heavy_fields_masks_pdf():
    data = {"pdf": "base64....", "estado": "AC", "nested": {"pdf": "otro"}}
    cleaned = remove_heavy_fields(data)
    assert cleaned["pdf"] == "[PDF_OMITIDO]"
    assert cleaned["nested"]["pdf"] == "[PDF_OMITIDO]"
    assert cleaned["estado"] == "AC"


def test_to_raw_json_serializes_non_ascii():
    assert "CAMPAÑA" in to_raw_json({"CAMPAÑA": "2025/2026"})


def test_normalize_comparable_ignores_accents_case_and_punctuation():
    assert normalize_comparable("Maíz") == "MAIZ"
    assert normalize_comparable("COLZA  00    CANOLA") == normalize_comparable("Colza 00 / Canola") == "COLZA 00 CANOLA"
    assert normalize_comparable("Anulado por Contra Documento") == "ANULADO POR CONTRA DOCUMENTO"
    assert normalize_comparable(None) == ""
