from pathlib import Path

from afip_arca_sync.config.profile import Profile, ProfileStore, extract_sheet_id_from_url
from afip_arca_sync.config.legacy_env import load_legacy_profile


def _make_valid_profile(tmp_path: Path) -> Profile:
    cert = tmp_path / "cert.crt"
    key = tmp_path / "key.key"
    sa = tmp_path / "service_account.json"
    cert.write_text("cert")
    key.write_text("key")
    sa.write_text("{}")

    return Profile(
        name="Empresa Demo",
        afip_cuit="30708762233",
        afip_cert_path=str(cert),
        afip_key_path=str(key),
        google_service_account_path=str(sa),
        google_sheet_id="abc123",
    )


def test_profile_slug_is_derived_from_name():
    profile = Profile(name="Mi Empresa S.R.L.")
    assert profile.slug == "mi-empresa-s-r-l"


def test_profile_sheet_name_falls_back_to_default_when_missing():
    profile = Profile(name="X")
    assert profile.sheet_name("cp") == "CP"
    assert profile.sheet_name("padron_cuit") == "padron_cuit"


def test_profile_sheet_name_uses_custom_override():
    profile = Profile(name="X")
    profile.sheet_names["cp"] = "CartasDePorte"
    assert profile.sheet_name("cp") == "CartasDePorte"


def test_profile_validation_errors_when_files_missing():
    profile = Profile(name="X", afip_cuit="123", afip_cert_path="no-existe.crt")
    errors = profile.validation_errors()
    assert any("certificado" in e.lower() for e in errors)
    assert not profile.is_valid()


def test_profile_validation_passes_with_real_files(tmp_path):
    profile = _make_valid_profile(tmp_path)
    assert profile.is_valid(), profile.validation_errors()


def test_extract_sheet_id_from_full_url():
    url = "https://docs.google.com/spreadsheets/d/16WbEsCETHf97y5veXGOQQc-9kcrvIuODwqZyJaMA0fQ/edit#gid=0"
    assert extract_sheet_id_from_url(url) == "16WbEsCETHf97y5veXGOQQc-9kcrvIuODwqZyJaMA0fQ"


def test_extract_sheet_id_from_bare_id():
    assert extract_sheet_id_from_url("bare-id-123") == "bare-id-123"


def test_profile_store_roundtrip(tmp_path):
    store_dir = tmp_path / "profiles"
    store_dir.mkdir()
    store = ProfileStore(base_dir=store_dir)
    profile = _make_valid_profile(tmp_path)

    store.save(profile)
    assert store.exists(profile.slug)

    loaded = store.load(profile.slug)
    assert loaded.name == profile.name
    assert loaded.afip_cuit == profile.afip_cuit
    assert loaded.google_sheet_id == profile.google_sheet_id

    assert profile.slug in store.list_slugs()

    store.delete(profile.slug)
    assert not store.exists(profile.slug)


def test_load_legacy_profile_resolves_relative_paths(tmp_path):
    (tmp_path / "credentials").mkdir()
    env_path = tmp_path / ".env"
    env_path.write_text(
        "AFIP_ENV=prod\n"
        "AFIP_CUIT=30708762233\n"
        "AFIP_CERT_PATH=credentials/afip_cert.crt\n"
        "AFIP_KEY_PATH=credentials/afip_private.key\n"
        "GOOGLE_SERVICE_ACCOUNT_PATH=credentials/google_service_account.json\n"
        "GOOGLE_SHEET_ID=16WbEsCETHf97y5veXGOQQc-9kcrvIuODwqZyJaMA0fQ\n"
        "ALERT_EMAILS=a@x.com,b@x.com\n",
        encoding="utf-8",
    )

    profile = load_legacy_profile(
        env_path, profile_name="Migrado", arca_razon_social_candidates=["MI EMPRESA S.R.L."]
    )

    assert profile.afip_cuit == "30708762233"
    assert profile.afip_cert_path == str(tmp_path / "credentials" / "afip_cert.crt")
    assert profile.google_sheet_id == "16WbEsCETHf97y5veXGOQQc-9kcrvIuODwqZyJaMA0fQ"
    assert profile.alert_emails == ["a@x.com", "b@x.com"]
    assert profile.arca_razon_social_candidates == ["MI EMPRESA S.R.L."]
