import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from afip_arca_sync.afip.wsaa import TicketAcceso, WSAACacheError, WSAAClient


@pytest.fixture
def client(tmp_path):
    cert = tmp_path / "cert.crt"
    key = tmp_path / "key.key"
    cert.write_text("fake-cert")
    key.write_text("fake-key")

    cache_dir = tmp_path / "cache"

    return WSAAClient(
        cert_path=cert, key_path=key, cache_dir=cache_dir, environment="prod",
        wsdl_url="https://wsaa.example/LoginCms?WSDL",
    )


def _make_ta(expiration_time: datetime, service: str = "wscpe", environment: str = "prod") -> TicketAcceso:
    return TicketAcceso(
        token="tok", sign="sig",
        generation_time=(expiration_time - timedelta(hours=12)).isoformat(),
        expiration_time=expiration_time.isoformat(),
        service=service, environment=environment,
    )


def test_client_raises_when_cert_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        WSAAClient(cert_path=tmp_path / "no.crt", key_path=tmp_path / "no.key", cache_dir=tmp_path)


def test_invalid_environment_raises(tmp_path):
    cert = tmp_path / "c.crt"
    key = tmp_path / "k.key"
    cert.write_text("x")
    key.write_text("x")

    with pytest.raises(ValueError):
        WSAAClient(cert_path=cert, key_path=key, cache_dir=tmp_path, environment="staging", wsdl_url="https://x")


def test_save_and_load_valid_cached_ta(client):
    ta = _make_ta(datetime.now(timezone.utc) + timedelta(hours=6))
    client._save_ta_to_cache(ta)

    loaded = client._load_cached_ta("wscpe")
    assert loaded is not None
    assert loaded.token == "tok"


def test_cached_ta_expiring_soon_is_not_reused(client):
    ta = _make_ta(datetime.now(timezone.utc) + timedelta(minutes=2))
    client._save_ta_to_cache(ta)

    assert client._load_cached_ta("wscpe") is None


def test_cached_ta_for_different_service_is_ignored(client):
    ta = _make_ta(datetime.now(timezone.utc) + timedelta(hours=6), service="wslpg")
    client._save_ta_to_cache(ta)

    assert client._load_cached_ta("wscpe") is None


def test_get_ta_reuses_cache_without_calling_wsaa(client, monkeypatch):
    ta = _make_ta(datetime.now(timezone.utc) + timedelta(hours=6))
    client._save_ta_to_cache(ta)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("No deberia llamar a WSAA si hay cache vigente")

    monkeypatch.setattr(client, "call_login_cms", fail_if_called)

    result = client.get_ta("wscpe")
    assert result.token == "tok"


def test_get_ta_calls_wsaa_when_no_cache(client, monkeypatch):
    called = {}

    def fake_sign_tra(tra_xml):
        return "fake-cms-base64"

    def fake_call_login_cms(cms_base64, **kwargs):
        called["cms"] = cms_base64
        return (
            "<loginTicketResponse><header>"
            "<generationTime>2026-01-01T00:00:00-03:00</generationTime>"
            "<expirationTime>2026-01-01T12:00:00-03:00</expirationTime>"
            "</header><credentials><token>abc</token><sign>def</sign></credentials>"
            "</loginTicketResponse>"
        )

    monkeypatch.setattr(client, "sign_tra", fake_sign_tra)
    monkeypatch.setattr(client, "call_login_cms", fake_call_login_cms)

    ta = client.get_ta("wscpe", use_cache=False)

    assert ta.token == "abc"
    assert ta.sign == "def"
    assert called["cms"] == "fake-cms-base64"


def _fail_if_wsaa_called(*args, **kwargs):
    raise AssertionError("No deberia pedir un TA nuevo a WSAA")


def test_unreadable_cache_raises_without_calling_wsaa(client, monkeypatch):
    # Corte de E/S del disco: el archivo existe pero no se puede leer.
    client._save_ta_to_cache(_make_ta(datetime.now(timezone.utc) + timedelta(hours=6)))
    cache_path = client._get_cache_path("wscpe")
    original_read_text = Path.read_text

    def read_text_con_error(self, *args, **kwargs):
        if self == cache_path:
            raise PermissionError(13, "Acceso denegado", str(self))
        return original_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text_con_error)
    monkeypatch.setattr(client, "sign_tra", _fail_if_wsaa_called)
    monkeypatch.setattr(client, "call_login_cms", _fail_if_wsaa_called)

    with pytest.raises(WSAACacheError):
        client.get_ta("wscpe")


def test_missing_cache_dir_raises_without_calling_wsaa(client, monkeypatch):
    # El directorio de cache se crea al inicializar: si desaparece, el disco no esta disponible.
    shutil.rmtree(client.cache_dir)
    monkeypatch.setattr(client, "sign_tra", _fail_if_wsaa_called)
    monkeypatch.setattr(client, "call_login_cms", _fail_if_wsaa_called)

    with pytest.raises(WSAACacheError):
        client.get_ta("wscpe")


def test_missing_or_corrupt_cache_file_requests_new_ta(client):
    assert client._load_cached_ta("wscpe") is None

    client._get_cache_path("wscpe").write_text('{"token": "tok", "sign"', encoding="utf-8")
    assert client._load_cached_ta("wscpe") is None
