"""Authenticated, non-persistent comparison at the saved caption destination."""
import asyncio

from aiohttp import web

from .config_store import ConfigurationStoreError
from .management import STYLE, safe
from .model_catalog import CatalogError, catalog_provider
from .provider_probe import ProbeError, compare_caption_reply, synthetic_caption_scene


def comparison_form(grants, csrf, revision, destination):
    grant = grants.issue("aikey", "caption-comparison", revision, csrf)
    if not grant:
        return "<p>Comparison forms are temporarily full. Reload later.</p>"
    hidden = {"csrf": csrf, "revision": revision, "grant": grant}
    return ("<form method='post' action='/management/models/compare'><h2>Compare caption models</h2>"
            + "".join(f"<input type='hidden' name='{k}' value='{safe(v)}'>" for k, v in hidden.items())
            + f"<p>API destination: {safe(destination)}. The provider may forward requests; "
              "a local endpoint does not prove local execution.</p>"
              "<p>Both models receive the same generated shapes and prompt, never camera media. "
              "Enter two different model IDs. This does not save either selection.</p>"
              "<label>First model ID<input name='first' maxlength='128' required></label>"
              "<label>Second model ID<input name='second' maxlength='128' required></label>"
              "<label><input type='checkbox' name='acknowledge_cost' value='yes' required> "
              "Send two synthetic requests. Provider charges may apply outside camera caps.</label>"
              "<button>Compare models</button></form>")


async def compare(site, request):
    from .control_site import _page
    fields = await request.post()
    csrf = fields.get("csrf")
    if not isinstance(csrf, str) or not site._session(request, mutate=True, csrf=csrf):
        raise web.HTTPForbidden()
    expected = {"csrf", "revision", "grant", "first", "second", "acknowledge_cost"}
    if (set(fields) != expected or any(len(fields.getall(k)) != 1 or not isinstance(fields[k], str)
                                       for k in expected)
            or fields["acknowledge_cost"] != "yes" or fields["first"] == fields["second"]):
        raise web.HTTPBadRequest(text="Two distinct model IDs and cost acknowledgement are required.")
    store, revision = site.aikey, fields["revision"]
    if store is None:
        raise web.HTTPNotFound()
    models = (fields["first"], fields["second"])
    try:
        # Apply the same role/model restrictions as the saved-selection preview.
        for model in models:
            await asyncio.to_thread(store.preview_role_model, revision, "caption", model)
        saved, state, lab = await asyncio.to_thread(store.catalog_configuration, revision, "caption")
    except (ConfigurationStoreError, OSError):
        raise web.HTTPConflict(text="Invalid selection or stale configuration. Reload the workspace.")
    try:
        site._probe_grants.begin(fields["grant"], "aikey", "caption-comparison", revision, csrf)
    except ProbeError as exc:
        if str(exc) == "probe_busy":
            raise web.HTTPTooManyRequests(headers={"Retry-After": "30"})
        raise web.HTTPConflict(text="Reload the workspace for a fresh comparison.")
    cards = []
    site._audit("provider_probe", "comparison_started", "aikey")
    try:
        providers = [await asyncio.to_thread(catalog_provider, {**saved, "model": model}, speech=False,
                     host_state=store.path.parent, runtime_state=state, lab=lab) for model in models]
        image = synthetic_caption_scene()
        for provider in providers:
            if not site._session(request):
                raise web.HTTPForbidden()
            if (await asyncio.to_thread(store.snapshot)).revision != revision:
                raise web.HTTPConflict(text="Settings changed; comparison stopped. Charges may apply.")
            try:
                reply, reported, elapsed = await compare_caption_reply(provider, image)
                result = (f"<p>Provider-reported ID: {safe(reported)}</p><p>Elapsed: {elapsed} ms</p>"
                          f"<p>Provider response: {safe(reply)}</p>")
            except ProbeError:
                result = "<p>No usable response. No retry; a charge may have occurred.</p>"
            cards.append(f"<article><h2>{safe(provider.model)}</h2>{result}</article>")
        if not site._session(request):
            raise web.HTTPForbidden()
        if (await asyncio.to_thread(store.snapshot)).revision != revision:
            raise web.HTTPConflict(text="Settings changed; results are stale. Charges may apply.")
    except CatalogError:
        raise web.HTTPConflict(text="Saved caption destination or credential unavailable. No request sent.")
    except (ConfigurationStoreError, OSError):
        raise web.HTTPConflict(text="Configuration unavailable; results withheld. Charges may apply.")
    finally:
        site._probe_grants.finish()
    site._audit("provider_probe", "comparison_finished", "aikey")
    return _page("Caption model comparison", "<div class='ops'><h1>Caption model comparison</h1>"
                 + f"<p>Requested API destination: {safe(providers[0].url)}. Execution location and "
                   "internal model identity are not verified. No settings changed.</p><div class='fleet'>"
                 + "".join(cards) + "</div><p><a href='/management/models'>Caption workspace</a></p></div>",
                 extra_style=STYLE)
