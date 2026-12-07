"""Tests for bounded threshold-0 native presence checks."""
from aiohttp import web
import pytest

from aikey.index_native import NativeIndexError
from test_index_native import authorized, index_session
from test_native_camera_status import controller


def _response(detections, *, start_ms=1000, end_ms=2000):
    return {
        "searchCondition": {"startTime": start_ms, "endTime": end_ms},
        "detections": detections,
    }


async def test_presence_exact_event_match_and_exact_query_params(tmp_path, monkeypatch):
    seen_queries = []

    async def detection_nls(request):
        authorized(request)
        seen_queries.append(dict(request.query))
        return web.json_response(_response([
            {"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"},
        ]))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "present",
                "reason": "ok",
                "matched": 1,
                "returned": 1,
            }
            assert "event-1" not in repr(outcome)
            assert "camera-a" not in repr(outcome)
            assert "a delivery van" not in repr(outcome)
        assert native.logout_acknowledged
    assert seen_queries == [{
        "searchText": "a delivery van",
        "minSimilarity": "0",
        "cameras": "camera-a",
        "start": "1000",
        "end": "2000",
        "ignoreTimeFilterFromText": "true",
    }]


async def test_presence_two_rows_one_matching_returns_present(tmp_path, monkeypatch):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(_response([
            {"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-2"},
            {"objectId": "obj-2", "cameraId": "camera-a", "eventId": "event-1"},
        ]))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "present",
                "reason": "ok",
                "matched": 1,
                "returned": 2,
            }
        assert native.logout_acknowledged


async def test_presence_empty_detections_with_valid_window_returns_absent(tmp_path, monkeypatch):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(_response([], start_ms=0, end_ms=5000))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "missing object",
                camera_id="camera-a",
                start_ms=0,
                end_ms=5000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "absent",
                "reason": "ok",
                "matched": 0,
                "returned": 0,
            }
        assert native.logout_acknowledged


async def test_presence_different_event_in_same_window_is_unverifiable(tmp_path, monkeypatch):
    """Regression: another event on the same camera and window must never yield present."""
    async def detection_nls(request):
        authorized(request)
        return web.json_response(_response([
            {"objectId": "obj-2", "cameraId": "camera-a", "eventId": "event-2"},
        ]))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome["verdict"] != "present"
            assert outcome == {
                "verdict": "unverifiable",
                "reason": "other_events_only",
                "matched": 0,
                "returned": 1,
            }
        assert native.logout_acknowledged


@pytest.mark.parametrize("rows", [
    [{"objectId": "obj-1", "cameraId": "camera-a"}],
    [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": None}],
    [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": ""}],
    [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": 123}],
    [
        {"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"},
        {"objectId": "obj-2", "cameraId": "camera-a"},
    ],
])
async def test_presence_missing_event_id_is_unverifiable(tmp_path, monkeypatch, rows):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(_response(rows))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "unverifiable",
                "reason": "event_identity_unavailable",
                "matched": 0,
                "returned": len(rows),
            }
        assert native.logout_acknowledged


@pytest.mark.parametrize("rows", [
    [{"objectId": "obj-1", "cameraId": "camera-b", "eventId": "event-1"}],
    [{"objectId": "obj-1", "eventId": "event-1"}],
    ["not-a-dict"],
    [
        {"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"},
        {"objectId": "obj-2", "cameraId": "camera-b", "eventId": "event-2"},
    ],
])
async def test_presence_camera_scope_mismatch_is_unverifiable(tmp_path, monkeypatch, rows):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(_response(rows))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "unverifiable",
                "reason": "camera_scope_mismatch",
                "matched": 0,
                "returned": len(rows),
            }
        assert native.logout_acknowledged


@pytest.mark.parametrize("body", [
    {
        "searchCondition": {"startTime": 999, "endTime": 2000},
        "detections": [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"}],
    },
    {
        "searchCondition": {"startTime": 1000, "endTime": 2001},
        "detections": [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"}],
    },
    {
        "detections": [{"objectId": "obj-1", "cameraId": "camera-a", "eventId": "event-1"}],
    },
    {
        "searchCondition": None,
        "detections": [],
    },
    {
        "searchCondition": {"startTime": False, "endTime": 2000},
        "detections": [],
    },
])
async def test_presence_window_echo_mismatch_is_unverifiable(tmp_path, monkeypatch, body):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(body)

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            outcome = await native.presence(
                "a delivery van",
                camera_id="camera-a",
                start_ms=1000 if body.get("searchCondition") != {"startTime": False, "endTime": 2000} else 0,
                end_ms=2000,
                event_id="event-1",
            )
            assert outcome == {
                "verdict": "unverifiable",
                "reason": "window_echo_mismatch",
                "matched": 0,
                "returned": len(body["detections"]),
            }
        assert native.logout_acknowledged


@pytest.mark.parametrize("body", [
    ["not", "a", "dict"],
    "string-body",
    123,
    None,
    {},
    {"detections": None},
    {"detections": {}},
    {"detections": "none"},
    {"detections": 2},
])
async def test_presence_malformed_body_raises_native_index_error(tmp_path, monkeypatch, body):
    async def detection_nls(request):
        authorized(request)
        return web.json_response(body)

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, _, _):
        native = index_session(reader)
        async with native:
            with pytest.raises(NativeIndexError, match="The native presence response is invalid"):
                await native.presence(
                    "a delivery van",
                    camera_id="camera-a",
                    start_ms=1000,
                    end_ms=2000,
                    event_id="event-1",
                )
        assert native.logout_acknowledged


@pytest.mark.parametrize("kwargs", [
    {"text": "", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "   ", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "x" * 1025, "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "bad\x00query", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "bad\nquery", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": "../other", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": "", "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": None, "start_ms": 100, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 200, "end_ms": 100, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": -1, "end_ms": 100, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": 2**53, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": None, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": None, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": True, "end_ms": 200, "event_id": "event-1"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": "../bad"},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": ""},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": None},
    {"text": "a van", "camera_id": "camera-a", "start_ms": 100, "end_ms": 200, "event_id": 123},
])
async def test_presence_admission_refusals_send_no_request(tmp_path, monkeypatch, kwargs):
    calls = 0

    async def detection_nls(request):
        nonlocal calls
        calls += 1
        return web.json_response(_response([], start_ms=100, end_ms=200))

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, seen, _):
        native = index_session(reader)
        async with native:
            with pytest.raises(NativeIndexError):
                await native.presence(**kwargs)
        assert native.logout_acknowledged
        assert calls == 0
        assert seen == [
            ("POST", "/api/auth/login"),
            ("GET", "/proxy/protect/api/bootstrap"),
            ("POST", "/api/auth/logout"),
        ]


async def test_search_still_refuses_min_similarity_zero(tmp_path, monkeypatch):
    calls = 0

    async def detection_nls(request):
        nonlocal calls
        calls += 1
        return web.json_response({"detections": []})

    async with controller(tmp_path, monkeypatch, additional_routes=[
        web.get("/proxy/protect/api/detection-nls", detection_nls),
    ]) as (reader, seen, _):
        native = index_session(reader)
        async with native:
            with pytest.raises(NativeIndexError, match="admission is invalid"):
                await native.search(
                    "a delivery van",
                    min_similarity=0,
                    camera_id="camera-a",
                    start_ms=100,
                    end_ms=200,
                )
        assert native.logout_acknowledged
        assert calls == 0
        assert seen == [
            ("POST", "/api/auth/login"),
            ("GET", "/proxy/protect/api/bootstrap"),
            ("POST", "/api/auth/logout"),
        ]
