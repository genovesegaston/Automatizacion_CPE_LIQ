import base64
import datetime

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from afip_arca_sync.afip.wsaa import WSAAClient


def _generate_self_signed_cert(passphrase: str = "") -> tuple[bytes, bytes]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "test.afip-arca-sync"),
    ])

    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(private_key, hashes.SHA256())
    )

    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode("utf-8"))
        if passphrase
        else serialization.NoEncryption()
    )
    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=encryption,
    )
    cert_pem = certificate.public_bytes(serialization.Encoding.PEM)

    return cert_pem, key_pem


@pytest.fixture
def client(tmp_path):
    cert_pem, key_pem = _generate_self_signed_cert()

    cert_path = tmp_path / "cert.crt"
    key_path = tmp_path / "key.key"
    cert_path.write_bytes(cert_pem)
    key_path.write_bytes(key_pem)

    return WSAAClient(
        cert_path=cert_path, key_path=key_path, cache_dir=tmp_path / "cache",
        environment="prod", wsdl_url="https://wsaa.example/LoginCms?WSDL",
    )


def test_sign_tra_returns_valid_der_cms(client):
    tra_xml = client.create_tra_xml("wscpe")

    cms_base64 = client.sign_tra(tra_xml)

    cms_bytes = base64.b64decode(cms_base64, validate=True)
    assert cms_bytes[0] == 0x30  # tag ASN.1 SEQUENCE, inicio de una estructura DER


def test_sign_tra_with_passphrase(tmp_path):
    cert_pem, key_pem = _generate_self_signed_cert(passphrase="secreta123")

    cert_path = tmp_path / "cert.crt"
    key_path = tmp_path / "key.key"
    cert_path.write_bytes(cert_pem)
    key_path.write_bytes(key_pem)

    client = WSAAClient(
        cert_path=cert_path, key_path=key_path, cache_dir=tmp_path / "cache",
        environment="prod", key_passphrase="secreta123",
        wsdl_url="https://wsaa.example/LoginCms?WSDL",
    )

    cms_base64 = client.sign_tra(client.create_tra_xml("wscpe"))
    assert base64.b64decode(cms_base64, validate=True)[0] == 0x30


def test_sign_tra_wrong_passphrase_raises_clear_error(tmp_path):
    cert_pem, key_pem = _generate_self_signed_cert(passphrase="secreta123")

    cert_path = tmp_path / "cert.crt"
    key_path = tmp_path / "key.key"
    cert_path.write_bytes(cert_pem)
    key_path.write_bytes(key_pem)

    client = WSAAClient(
        cert_path=cert_path, key_path=key_path, cache_dir=tmp_path / "cache",
        environment="prod", key_passphrase="incorrecta",
        wsdl_url="https://wsaa.example/LoginCms?WSDL",
    )

    with pytest.raises(RuntimeError, match="clave privada"):
        client.sign_tra(client.create_tra_xml("wscpe"))
