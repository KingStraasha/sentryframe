"""Loopback comparison exercises real signed forms and a disposable caption API."""
import re

from aiohttp import web
import pytest

from test_control_site_catalog import configured
from test_control_site_secrets import assert_private_page
from test_provider_probe import reply_for

ROUTE = "/management/models/compare"


async def comparison_fields(client):
    page = await (await client.get("/management/models")).text()
    form = page.split(f"action='{ROUTE}'", 1)[1].split("</form>", 1)[0]
    assert "required checked" not in form and "local endpoint does not prove local execution" in form
    return {**dict(re.findall(r"type='hidden' name='(\w+)' value='([^']+)'", form)),
            "first": "example-A", "second": "example-B", "acknowledge_cost": "yes"}


async def test_two_models_same_synthetic_input_safe_display_and_no_save(tmp_path):
    seen = []
    async def endpoint(request):
        payload = await request.json()
        seen.append((payload, request.path, request.headers["Authorization"]))
        first = len(seen) == 1
        return web.json_response({**reply_for("openai-compatible",
            "<b>red circle</b>" if first else "synthetic-vision-credential"),
            **({"model": "actual-A"} if first else {})})
    upstream, site, server, client, _, path = await configured(tmp_path, endpoint)
    try:
        original = path.read_bytes()
        fields = await comparison_fields(client)
        response = await client.post(ROUTE, data=fields, headers={"Origin": site.origin})
        body = await response.text()
        assert response.status == 200 and path.read_bytes() == original
        assert_private_page(response, body)
        assert [p["model"] for p, _, _ in seen] == ["example-A", "example-B"]
        assert seen[0][0]["messages"] == seen[1][0]["messages"]
        assert "data:image/png;base64," in str(seen[0][0]["messages"])
        assert all(path == "/vision/v1/chat/completions" and key == "Bearer synthetic-vision-credential"
                   for _, path, key in seen)
        assert "Provider-reported ID: actual-A" in body and "Provider-reported ID: Not reported" in body
        assert len(re.findall(r"Elapsed: \d+ ms", body)) == 2 and "&lt;b&gt;red circle&lt;/b&gt;" in body
        assert "Withheld (credential)" in body and "synthetic-vision-credential" not in body
        site._probe_grants.next_at = 0
        assert (await client.post(ROUTE, data=fields, headers={"Origin": site.origin})).status == 409
        assert len(seen) == 2
    finally:
        await client.close()
        await server.close()
        await upstream.close()


@pytest.mark.parametrize("change,status", [
    ({"first": "example-B"}, 400), ({"first": "../invalid"}, 409), ({"second": ""}, 409),
    ({"base_url": "https://example.invalid"}, 400), ({"csrf": "wrong"}, 403),
    ({"revision": "stale"}, 409), ({"acknowledge_cost": "no"}, 400), ({"grant": "wrong"}, 409),
])
async def test_refused_comparisons_send_nothing(tmp_path, change, status):
    seen = []
    async def endpoint(request):
        seen.append(request.path)
        return web.json_response({})
    upstream, site, server, client, _, path = await configured(tmp_path, endpoint)
    try:
        before = path.read_bytes()
        fields = await comparison_fields(client)
        result = await client.post(ROUTE, data={**fields, **change}, headers={"Origin": site.origin})
        assert result.status == status and not seen and before == path.read_bytes()
    finally:
        await client.close()
        await server.close()
        await upstream.close()


@pytest.mark.parametrize("stale", [False, True])
async def test_partial_failure_never_retries_or_sends_again_after_revision_change(tmp_path, stale):
    seen = []
    async def endpoint(request):
        seen.append((await request.json())["model"])
        if len(seen) == 1:
            if stale:
                path.write_bytes(path.read_bytes() + b"\n")
            return web.json_response({"error": "private provider failure"}, status=503)
        return web.json_response(reply_for("openai-compatible", "Two shapes"))
    upstream, site, server, client, _, path = await configured(tmp_path, endpoint)
    try:
        fields = await comparison_fields(client)
        result = await client.post(ROUTE, data=fields, headers={"Origin": site.origin})
        body = await result.text()
        assert "private provider failure" not in body and not site._probe_grants.busy
        if stale:
            assert result.status == 409 and seen == ["example-A"]
        else:
            assert result.status == 200 and seen == ["example-A", "example-B"]
            assert "No usable response" in body and "Two shapes" in body
    finally:
        await client.close()
        await server.close()
        await upstream.close()


async def test_invalid_unicode_fields_do_not_hide_other_result(tmp_path):
    seen = []
    async def endpoint(request):
        model = (await request.json())["model"]
        seen.append(model)
        first = model == "example-A"
        bad = chr(0xd800)
        return web.json_response({**reply_for("openai-compatible", bad if first else "Two shapes"),
                                  "model": bad if first else "actual-B"})
    upstream, site, server, client, _, path = await configured(tmp_path, endpoint)
    try:
        fields = await comparison_fields(client)
        response = await client.post(ROUTE, data=fields, headers={"Origin": site.origin})
        body = await response.text()
        assert response.status == 200 and body.count("Withheld (invalid Unicode)") == 2
        assert "Two shapes" in body and "actual-B" in body
        assert seen == ["example-A", "example-B"]
    finally:
        await client.close()
        await server.close()
        await upstream.close()
