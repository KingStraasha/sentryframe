"""Replay sanitized synthetic AI Port control exchanges against the candidate service.

The exchanges are independent test data, not captures. Passing them proves this
candidate's local contract only, never native acceptance by Protect.
"""

import hashlib
import json
from pathlib import Path
import ssl
import time

import pytest

from aikey.aiport_candidate import CandidateService
from aikey.tls import ensure_identity_certificate


FIXTURE = Path(__file__).parent / "fixtures" / "aiport-compatibility" / "aiport-control-v1.json"


def load_fixture():
    return json.loads(FIXTURE.read_text())


def _cases(name):
    return load_fixture()[name]


def private_file(path: Path, content: bytes):
    path.write_bytes(content)
    path.chmod(0o600)


def fixture_state(tmp_path):
    mac = load_fixture()["identity"]["mac"].replace(":", "").upper()
    cert, _ = ensure_identity_certificate(tmp_path, mac)
    private_file(tmp_path / "controller-ca.pem", cert.read_bytes())
    config = {"controller_ip": "192.168.10.1", "device_ip": "192.168.10.20", "mac": mac,
              "controller_pin": hashlib.sha256(ssl.PEM_cert_to_DER_cert(
                  cert.read_text())).hexdigest(),
              "firmware_version": load_fixture()["identity"]["firmware_version"]}
    private_file(tmp_path / "config.json", json.dumps(config).encode())
    return config


class Sink:
    def __init__(self):
        self.messages = []

    async def send_bytes(self, raw):
        self.messages.append(json.loads(raw))


async def replay(tmp_path, case):
    config = fixture_state(tmp_path)
    if case["preconditions"]["hello_diagnostic"]:
        config["diagnostic_hello_until"] = int(time.time()) + 60
    service = CandidateService(config, tmp_path)
    service._params_agreed = case["preconditions"]["params_agreed"]
    sink = Sink()
    try:
        await service._handle_diagnostic_frame(sink, json.dumps(case["request"]).encode())
        health = (await service._health(None)).text
    finally:
        await service.stop()
    return sink.messages, health


def assert_no_leak(case, messages, health):
    wire = json.dumps(messages)
    for forbidden in case["expect"]["must_not_contain"]:
        assert forbidden not in wire, case["id"]
        assert forbidden not in health, case["id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _cases("exchanges"), ids=lambda case: case["id"])
async def test_exchange_matches_candidate_reply(tmp_path, case):
    messages, health = await replay(tmp_path, case)
    assert len(messages) == 1, case["id"]
    reply = messages[0]
    assert reply["functionName"] == case["request"]["functionName"]
    assert reply["inResponseTo"] == case["request"]["messageId"]
    assert reply["statusCode"] == case["expect"]["statusCode"]
    assert reply["payload"] == case["expect"]["payload"]
    assert_no_leak(case, messages, health)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", _cases("negative_cases"), ids=lambda case: case["id"])
async def test_negative_case_is_silent_or_refused_without_echo(tmp_path, case):
    messages, health = await replay(tmp_path, case)
    expect = case["expect"]
    if expect.get("no_reply"):
        assert messages == [], case["id"]
    else:
        assert len(messages) == 1, case["id"]
        assert messages[0]["statusCode"] == expect["statusCode"]
        assert messages[0]["payload"] == expect["payload"]
    assert_no_leak(case, messages, health)


@pytest.mark.asyncio
async def test_onvif_stream_control_is_refused_without_echo(tmp_path):
    """OnvifStreamControl is refused, never acknowledged as ingest, without an operator-configured ingress."""
    secret = "synthetic-onvif-private-stream"
    for hello in (True, False):
        case = {"id": "inline", "preconditions": {"params_agreed": True,
                                                  "hello_diagnostic": hello},
                "request": {"functionName": "OnvifStreamControl", "messageId": 41,
                            "payload": {"uri": secret, "deviceID": "2A1122334455"}},
                "expect": {"must_not_contain": [secret, "2A1122334455"]}}
        directory = tmp_path / f"hello-{hello}"
        directory.mkdir(mode=0o700)
        messages, health = await replay(directory, case)
        assert [(m["functionName"], m["inResponseTo"], m["statusCode"], m["payload"])
                for m in messages] == [("OnvifStreamControl", 41, 501,
                                        {"description": "stream_ingest_unavailable"})]
        assert_no_leak(case, messages, health)
        counters = json.loads(health)
        assert counters["stream_controls_rejected"] == 1
        assert counters["stream_controls_started"] == 0
