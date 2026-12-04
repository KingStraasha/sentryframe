from datetime import datetime, timezone

import pytest

from aikey.admin_runtime import RuntimeObserver
from aikey.port_activity import activity_body
from test_admin_runtime_observation import target
from test_control_site_secrets import assert_private_page, signed_in
from test_processing_status import port_processing


@pytest.mark.parametrize("stamp,label", [
    ("2026-01-01T11:59:30+00:00", "Last observed:"),
    ("2026-01-01T11:59:29+00:00", "Stale sample:"),
    ("2026-01-01T12:01:00+00:00", "Observation time unavailable"),
    (None, "Observation time unavailable"),
])
def test_sample_age_and_missing_counters(stamp, label):
    body = activity_body({"profile": "aiport:west", "observed_at": stamp,
        "runtime": {"cameras": [{"ordinal": 1, "camera_name": "<Front>", "events_entered": 0}]}},
        now=datetime(2026, 1, 1, 12, tzinfo=timezone.utc))
    assert label in body and "Local event entries</dt><dd>0" in body
    assert "Stream active</dt><dd>Not reported" in body and "&lt;Front&gt;" in body


async def test_port_activity_uses_one_pinned_peer_and_no_mutations(tmp_path):
    site, server, client, cookie, key = await signed_in(tmp_path)
    path = "/management/ports/aiport/activity"
    peer = None
    try:
        assert path in await (await client.get("/management")).text()
        assert "No runtime target configured" in await (await client.get(path)).text()
        payload = port_processing()
        payload["pool_cameras"][0].update(events_entered=3, active_tracks=1, stream_full_frames=17, successes=5, api_failures=2)
        peer, calls, url = await target(site.aiport.path.parent, payload)
        site.runtime_observer = RuntimeObserver(site._backup_profiles(), {"aiport": url})
        before = site.aiport.path.read_bytes()
        page = await client.get(path)
        body = await page.text()
        assert_private_page(page, body)
        assert page.status == 200 and "Last observed:" in body and "Runtime camera 1" in body
        for label, count in (("Attempts completed without error", 5), ("API detection errors", 2),
                             ("Active tracks", 1), ("Full-frame samples", 17), ("Local event entries", 3)):
            assert f"{label}</dt><dd>{count}</dd>" in body
        assert "CANARY" not in body and "2A1122334455" not in body
        assert "<form" not in body and "<img" not in body and "<video" not in body
        assert (await client.post(path)).status == 405
        assert (await client.get(path + "?url=http://external")).status == 400
        assert (await client.get(path.replace("aiport", "aikey"))).status == 404
        assert len(calls) == 1 and site.aiport.path.read_bytes() == before
        await peer.close()
        site.runtime_observer.cache.clear()
        failed = await (await client.get(path)).text()
        assert "Runtime observation unavailable" in failed and "Runtime camera 1" not in failed
        await client.post("/logout", data={"csrf": site.security.csrf_token(cookie)},
                          headers={"Origin": site.origin}, allow_redirects=False)
        assert (await client.get(path, allow_redirects=False)).status == 303
    finally:
        if peer:
            await peer.close()
        await client.close()
        await server.close()
