"""Synthetic zone-scoped motion for AI Port paired cameras."""

from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from aikey.aiport_motion import (MotionDetector, MotionSettingsError,
                                 motion_event_payload, parse_motion_settings)


CAMERA = "2A1122334455"
LEFT_HALF = [0, 0, 500, 0, 500, 1000, 0, 1000]


def settings(*, enable=True, zones=None, start=1000, stop=2000):
    return {"algoVersion": "beta", "deviceID": CAMERA, "enable": enable,
            "eventMaxDurationMSec": 300_000, "bgmodel": "default",
            "lingerEventStartMSec": start, "lingerEventStopMSec": stop,
            "zones": zones if zones is not None else {
                "1": {"coord": LEFT_HALF, "level": 50, "triggerLight": True}}}


def frame(box=None, *, brightness=230, background=40):
    image = Image.new("RGB", (320, 180), (background,) * 3)
    if box is not None:
        ImageDraw.Draw(image).rectangle(box, fill=(brightness,) * 3)
    data = BytesIO()
    image.save(data, format="JPEG", quality=85)
    return data.getvalue()


STILL = frame()
IN_ZONE = frame((40, 40, 110, 160))
OUT_OF_ZONE = frame((210, 40, 280, 160))


def test_parses_exact_envelope_and_rejects_other_camera_or_geometry():
    policy = parse_motion_settings(settings(), camera_mac=CAMERA)
    assert policy.enabled and policy.linger_start_ms == 1000
    assert [(zone.zone_id, zone.level) for zone in policy.zones] == [(1, 50)]
    with pytest.raises(MotionSettingsError, match="wrong_camera"):
        parse_motion_settings(settings(), camera_mac="2A1122334456")
    for zone in ({"coord": [0, 0, 1000], "level": 50},
                 {"coord": LEFT_HALF, "level": 101},
                 {"coord": LEFT_HALF, "level": 50, "extra": 1}):
        with pytest.raises(MotionSettingsError):
            parse_motion_settings(settings(zones={"1": zone}), camera_mac=CAMERA)
    raw = settings()
    raw["unknown"] = True
    with pytest.raises(MotionSettingsError):
        parse_motion_settings(raw, camera_mac=CAMERA)


def test_motion_starts_after_linger_only_inside_its_zone_and_stops():
    detector = MotionDetector(parse_motion_settings(settings(), camera_mac=CAMERA))
    assert detector.observe(STILL, now=0) == ()
    # Change outside the zone never starts motion.
    for step in range(4):
        image = OUT_OF_ZONE if step % 2 == 0 else STILL
        assert detector.observe(image, now=0.5 + step * 0.5) == ()
    assert not detector.active
    detector = MotionDetector(parse_motion_settings(settings(), camera_mac=CAMERA))
    detector.observe(STILL, now=0)
    assert detector.observe(IN_ZONE, now=1.0) == ()          # linger 1 s
    assert detector.observe(IN_ZONE, now=1.5) == ()
    start, = detector.observe(IN_ZONE, now=2.0)
    assert start.edge == "start" and set(start.levels) == {"1"}
    edges = ()
    now = 2.5
    while not edges:
        edges = detector.observe(STILL, now=now)
        now += 0.5
        assert now < 30
    stop, = edges
    assert stop.edge == "stop"
    assert detector.snapshot()["starts"] == detector.snapshot()["stops"] == 1


def test_whole_frame_change_and_disabled_policy_do_not_start_motion():
    detector = MotionDetector(parse_motion_settings(
        settings(start=0), camera_mac=CAMERA))
    detector.observe(frame(), now=0)
    bright = BytesIO()
    Image.new("RGB", (320, 180), (240, 240, 240)).save(bright, format="JPEG")
    assert detector.observe(bright.getvalue(), now=0.5) == ()
    assert detector.snapshot()["scene_changes"] == 1
    disabled = MotionDetector(parse_motion_settings(
        settings(enable=False, start=0), camera_mac=CAMERA))
    for index, image in enumerate((STILL, IN_ZONE, STILL, IN_ZONE)):
        assert disabled.observe(image, now=index) == ()


def test_low_light_flicker_is_quiet_but_local_motion_still_starts():
    detector = MotionDetector(parse_motion_settings(settings(), camera_mac=CAMERA))
    # Dim grayscale scene with sustained small exposure fluctuations.
    for index, value in enumerate((5, 9, 4, 8, 5, 9)):
        assert detector.observe(frame(background=value), now=index * 0.5) == ()
    # A local change remains detectable without brightening the whole scene.
    target = frame((40, 40, 110, 160), background=6, brightness=38)
    assert detector.observe(target, now=3.0) == ()
    assert detector.observe(target, now=3.5) == ()
    start, = detector.observe(target, now=4.0)
    assert start.edge == "start" and set(start.levels) == {"1"}
    assert detector.snapshot()["scene_changes"] == 0


def test_motion_payload_matches_protects_required_fields():
    detector = MotionDetector(parse_motion_settings(settings(start=0), camera_mac=CAMERA))
    detector.observe(STILL, now=0)
    start, = detector.observe(IN_ZONE, now=0.5)
    payload = motion_event_payload(CAMERA, start, clock_wall_ms=1_700_000_000_000)
    assert {"clockBestMonotonic", "clockBestWall", "clockMonotonic", "clockStream",
            "clockStreamRate", "clockWall", "edgeType", "eventId", "eventType",
            "motionHeatmap", "motionSnapshot"} <= set(payload)
    assert (payload["eventType"], payload["edgeType"]) == ("motion", "start")
    assert payload["deviceID"] == CAMERA


def test_short_gaps_keep_one_event_and_small_distant_motion_starts():
    detector = MotionDetector(parse_motion_settings(
        settings(start=3000, stop=3000,
                 zones={"1": {"coord": [0, 0, 1000, 0, 1000, 1000, 0, 1000],
                              "level": 50}}), camera_mac=CAMERA))
    detector.observe(STILL, now=0)
    # A small figure (about 2% of the frame) walking, with one unchanged
    # sample in between, still completes the 3 s start linger.
    positions = [(40, 60, 64, 110), (90, 60, 114, 110), (90, 60, 114, 110),
                 (140, 60, 164, 110), (190, 60, 214, 110), (240, 60, 264, 110),
                 (280, 60, 304, 110), (230, 60, 254, 110)]
    edges = []
    for step, box in enumerate(positions):
        edges += detector.observe(frame(box), now=0.5 + step * 0.5)
    assert [edge.edge for edge in edges] == ["start"]
    # Movement that pauses for 5 s stays in the same event.
    now = 4.5
    for _ in range(10):
        edges += detector.observe(frame((230, 60, 254, 110)), now=now)
        now += 0.5
    edges += detector.observe(frame((100, 60, 124, 110)), now=now)
    assert [edge.edge for edge in edges] == ["start"]
    while len(edges) < 2:
        now += 0.5
        edges += detector.observe(frame((100, 60, 124, 110)), now=now)
        assert now < 40
    assert edges[-1].edge == "stop"
    assert sum(detector.snapshot()["change_bands"].values()) == detector.frames - 1


def test_missing_frames_do_not_satisfy_motion_start_linger():
    detector = MotionDetector(parse_motion_settings(settings(), camera_mac=CAMERA))
    detector.observe(STILL, now=0)
    assert detector.observe(IN_ZONE, now=0.5) == ()
    # No observations during a decoder outage.
    assert detector.observe(IN_ZONE, now=30.5) == ()
    assert detector.observe(IN_ZONE, now=31.0) == ()
    edge, = detector.observe(IN_ZONE, now=31.5)
    assert edge.edge == "start"


def test_resumed_motion_drops_old_zone_and_tolerates_one_fps_jitter():
    right = [500, 0, 1000, 0, 1000, 1000, 500, 1000]
    detector = MotionDetector(parse_motion_settings(settings(zones={
        "1": {"coord": LEFT_HALF, "level": 50}, "2": {"coord": right, "level": 50},
    }), camera_mac=CAMERA))
    detector.observe(STILL, now=0)
    detector.observe(frame((40, 40, 110, 160), brightness=80), now=1)
    assert detector.last_peak_permille > 0
    assert detector.observe(OUT_OF_ZONE, now=31) == ()
    start, = detector.observe(OUT_OF_ZONE, now=32.1)
    assert start.edge == "start" and set(start.levels) == {"2"}
    assert detector.observe(OUT_OF_ZONE, now=65) == ()
    stop, = detector.observe(OUT_OF_ZONE, now=333)
    assert stop.edge == "stop"


@pytest.mark.asyncio
async def test_pool_motion_uses_receive_time_not_callback_time():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from aikey.aiport_candidate import CandidateService
    detector = MotionDetector(parse_motion_settings(settings(), camera_mac=CAMERA))
    service = SimpleNamespace(_held_followup=SimpleNamespace(tracking=lambda _: False),
                              _pool_motion={CAMERA: detector}, _pool_event_enabled=lambda: True,
                              _pool_motion_timeline={}, _publish_motion_edges=AsyncMock(),
                              _camera_engine=None, _inference=None)
    spy = Mock(wraps=detector.observe)
    detector.observe = spy
    for stamp, image in [(0, STILL), (500, IN_ZONE), (30500, IN_ZONE), (31500, IN_ZONE)]:
        await CandidateService._observe_pool_frame(service, CAMERA, image, captured_monotonic_ms=stamp)
    assert [c.kwargs["now"] for c in spy.call_args_list] == [0, 0.5, 30.5, 31.5]
    assert [len(c.args[1]) for c in service._publish_motion_edges.call_args_list] == [0, 0, 0, 1]
