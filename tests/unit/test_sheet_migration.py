import pytest

from afip_arca_sync.cli import _load_profile, build_parser
from afip_arca_sync.config.profile import Profile, ProfileStore
from afip_arca_sync.sheets import client as sheets_client_module
from afip_arca_sync.sheets.migration import MigrationError, copy_roles

from tests.fakes import FakeSheetsClient


def _profile() -> Profile:
    return Profile(name="Demo", google_sheet_id="PROD_ID", google_sheet_id_test="TEST_ID")


def test_sheet_id_for_target():
    profile = _profile()
    assert profile.active_sheet_id() == "PROD_ID"
    profile.sheet_target = "test"
    assert profile.active_sheet_id() == "TEST_ID"

    with pytest.raises(ValueError):
        Profile(name="X", google_sheet_id="P").sheet_id_for("test")


def test_validation_requires_test_id_when_target_is_test():
    profile = Profile(name="X", google_sheet_id="P", sheet_target="test")
    assert any("TEST" in error for error in profile.validation_errors())


def test_build_sheets_client_uses_target_sheet_id(monkeypatch):
    created = {}

    class Recorder:
        def __init__(self, service_account_path, sheet_id):
            created["sheet_id"] = sheet_id

    monkeypatch.setattr(sheets_client_module, "GoogleSheetsClient", Recorder)
    profile = _profile()

    sheets_client_module.build_sheets_client(profile)
    assert created["sheet_id"] == "PROD_ID"

    profile.sheet_target = "test"
    sheets_client_module.build_sheets_client(profile)
    assert created["sheet_id"] == "TEST_ID"

    sheets_client_module.build_sheets_client(profile, target="prod")
    assert created["sheet_id"] == "PROD_ID"


def test_copy_prod_to_test_replaces_base_roles():
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    prod.seed("CP", ["CTG", "PESO"], [["1", 100], ["2", 200]])
    prod.seed("LPG", ["COE"], [["9"]])
    test.seed("CP", ["CTG", "PESO"], [["viejo", 1]])

    results = copy_roles(_profile(), "prod", "test", source_client=prod, dest_client=test)

    assert test.sheets["CP"] == [["CTG", "PESO"], ["1", 100], ["2", 200]]
    assert test.sheets["LPG"] == [["COE"], ["9"]]
    assert {r.role: r.rows for r in results} == {"cp": 2, "lpg": 1}
    assert test.logs[-1]["modulo"] == "COPIA_HOJAS"


def test_copy_to_prod_requires_confirm():
    prod, test = FakeSheetsClient(), FakeSheetsClient()
    test.seed("CERT", ["COE"], [["332"]])

    with pytest.raises(MigrationError):
        copy_roles(_profile(), "test", "prod", source_client=test, dest_client=prod)
    assert "CERT" not in prod.sheets

    copy_roles(_profile(), "test", "prod", roles=["cert"], confirm=True, source_client=test, dest_client=prod)
    assert prod.sheets["CERT"] == [["COE"], ["332"]]


def test_copy_rejects_same_sheet_and_unknown_roles():
    same = Profile(name="X", google_sheet_id="A", google_sheet_id_test="A")
    with pytest.raises(MigrationError):
        copy_roles(same, "prod", "test", source_client=FakeSheetsClient(), dest_client=FakeSheetsClient())
    with pytest.raises(MigrationError):
        copy_roles(_profile(), "prod", "test", roles=["no_existe"],
                   source_client=FakeSheetsClient(), dest_client=FakeSheetsClient())


def test_cli_sheet_target_flag_and_env(isolated_home, monkeypatch):
    ProfileStore().save(_profile())

    args = build_parser().parse_args(["update-trazabilidad", "--profile", "demo", "--sheet-target", "test"])
    assert _load_profile(args.profile, args.sheet_target).sheet_target == "test"

    monkeypatch.setenv("AFIP_ARCA_SYNC_SHEET_TARGET", "test")
    assert _load_profile("demo").sheet_target == "test"

    monkeypatch.delenv("AFIP_ARCA_SYNC_SHEET_TARGET")
    assert _load_profile("demo").sheet_target == "prod"
