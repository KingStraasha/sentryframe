"""Loopback-only qualification of the control TLS diagnostic, not a field certificate."""

from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
import ssl
import sys

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import pytest

from aikey.device import VerifiedConnector, _control_error_label
from aikey.tls import client_context, ensure_identity_certificate


def chain(path, legacy):
    ca, leaf = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "synthetic issuer")])
    now = datetime.now(timezone.utc)

    def builder(key, name):
        return (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()), False
            )
        )

    root = builder(ca, issuer).add_extension(
        x509.KeyUsage(False, False, False, False, False, True, True, None, None), True
    )
    if not legacy:
        root = root.add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
    cert = (
        builder(leaf, x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "loopback")]))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), False
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
    )
    pem = serialization.Encoding.PEM
    (path / "root.pem").write_bytes(root.sign(ca, hashes.SHA256()).public_bytes(pem))
    (path / "leaf.pem").write_bytes(cert.sign(ca, hashes.SHA256()).public_bytes(pem))
    (path / "leaf.key").write_bytes(
        leaf.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )


@pytest.mark.parametrize("legacy", [False, True], ids=["valid-issuer", "missing-basic-constraints"])
@pytest.mark.parametrize("strict_probe", [False, True], ids=["runtime-default", "add-strict-only"])
async def test_control_tls_verification(tmp_path, legacy, strict_probe):
    chain(tmp_path, legacy)
    ensure_identity_certificate(tmp_path, "020000000001")
    ctx = client_context(
        {"runtime": {"state_dir": str(tmp_path)}, "controller": {}},
        ca_file=str(tmp_path / "root.pem"),
    )
    assert bool(ctx.verify_flags & ssl.VERIFY_X509_STRICT) == (sys.version_info >= (3, 13))
    if strict_probe:
        ctx.verify_flags |= ssl.VERIFY_X509_STRICT
    assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(tmp_path / "leaf.pem", tmp_path / "leaf.key")
    hits = []

    async def endpoint(request):
        hits.append(True)
        return web.Response(text="synthetic")

    app = web.Application()
    app.router.add_get("/", endpoint)
    server = TestServer(app, host="127.0.0.1", scheme="https")
    await server.start_server(ssl=tls)
    try:
        async with aiohttp.ClientSession(
            connector=VerifiedConnector(ssl_context=ctx), trust_env=False
        ) as client:
            if legacy and ctx.verify_flags & ssl.VERIFY_X509_STRICT:
                with pytest.raises(aiohttp.ClientConnectorCertificateError) as error:
                    async with client.get(server.make_url("/")):
                        pytest.fail("strict validation accepted the synthetic legacy issuer")
                assert _control_error_label(error.value) == "ControllerTLSInvalidCA"
                assert not hits
            else:
                async with client.get(server.make_url("/")) as response:
                    assert await response.text() == "synthetic"
                assert hits == [True]
    finally:
        await server.close()
