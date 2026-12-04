from aiohttp.test_utils import TestClient, TestServer
import aiohttp
import pytest

from aikey.admin_security import AdminSecurity
from aikey.control_site import ControlSite
from aikey.management import card
from test_control_site import fixture


def test_card_distinguishes_saved_and_observed_and_escapes_camera_names():
    text = card("aiport:west", {"runtime": {"control_connected": False, "active_streams": 0},
                "saved_revision_matches_runtime_startup": False}, ["<Front>"], None)
    assert "Disconnected" in text and "Different from startup file" in text
    assert "&lt;Front&gt;" in text and "<Front>" not in text
    assert "Not observed" in card("aikey", {}, None, "test-model")


@pytest.mark.asyncio
async def test_management_routes_require_login_and_use_existing_write_boundary(tmp_path):
    key, port = fixture(tmp_path)
    password = "test-management-password"
    site = ControlSite(key, port, signing_key=b"s"*32,
                       password_record=AdminSecurity.create_password_record(password), port=8765)
    async with TestClient(TestServer(site.app()), cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
        site.origin = str(client.make_url("/")).rstrip("/")
        site.security = AdminSecurity(b"s"*32, site.origin, allow_loopback_http=True)
        for route in ["/management", "/management/models"]:
            assert (await client.get(route, allow_redirects=False)).status == 303
        await client.post("/login", data={"password":password}, headers={"Origin":site.origin})
        page = await client.get("/management")
        body = await page.text()
        assert page.status == 200 and page.headers["Cache-Control"] == "no-store"
        assert "AI Key" in body and "AI Port" in body and "2A1122334455" in body
        assert "No runtime timestamp available" in body
        model = await client.get("/management/models")
        text = await model.text()
        assert model.status == 200 and "/role-model-preview" in text and "/model-catalog" in text
        assert "name='csrf'" in text and "name='revision'" in text
