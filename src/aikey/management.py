"""Authenticated fleet overview; observations never trigger inference or device changes."""
import asyncio
from html import escape

from aiohttp import ClientError, web

from .admin_inventory import inventory_view
from .aiport_config_store import AiPortConfigurationError
from .camera_inventory import InventoryError
from .config_store import ConfigurationStoreError


STYLE = """
.ops{--ink:#112f34;--dim:#49636a;--line:#cbd9d7;color:var(--ink);overflow-wrap:anywhere}
.ops a{color:#075953;text-underline-offset:.2em}
.ops .mast,.ops .bar,.ops .device-head{display:flex;align-items:center;justify-content:space-between;gap:1rem;flex-wrap:wrap}
.ops .mast{padding:.75rem 0 1.15rem;border-bottom:1px solid var(--line);font-weight:700}
.ops .eyebrow,.ops dt{font:700 .74rem/1.5 ui-monospace,monospace;text-transform:uppercase;letter-spacing:.09em}
.ops .hero{border-radius:1rem;background:#10383a;color:white;padding:clamp(1.4rem,4vw,3rem);margin:1rem 0 1.75rem;
background-image:radial-gradient(ellipse at 100% 0%,#236568 0%,transparent 65%)}
.ops .hero h1{font-size:clamp(2.1rem,5vw,4rem);line-height:1.04;letter-spacing:-.045em;margin:.55rem 0}
.ops .hero p{color:#ddeded;max-width:60ch}
.ops .stats{display:flex;flex-wrap:wrap;gap:1rem 2.5rem;border-top:1px solid #477171;padding-top:1rem;margin:1.5rem 0 0}
.ops .stats div{display:grid;gap:.2rem}.ops dd{margin:0}.ops .stats dd{font-size:1.65rem;font-weight:650;font-variant-numeric:tabular-nums}
.ops .fleet{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:1rem}
.ops article,.ops .workspace{background:white;border:1px solid var(--line);border-radius:.9rem;padding:1.3rem;min-width:0}
.ops h2,.ops h3{letter-spacing:-.035em}.ops h3{font-size:1.45rem;margin:.5rem 0}
.ops .badge{font-size:.83rem;font-weight:650;padding:.3rem .65rem;background:#eef2f2;color:#43595d;border-radius:1rem}
.ops .yes{background:#d7f4e3;color:#155539}.ops .no{background:#ffead6;color:#783b0f}
.ops .device dt{color:var(--dim);margin-top:.95rem}.ops .device dd{margin-top:.15rem}
.ops .workspace{margin:1.2rem 0}.ops .jump{display:inline-block;background:#075953;color:white;padding:.65rem 1rem;border-radius:.5rem;text-decoration:none;font-weight:650}
.ops .checklist ol{padding-inline-start:1.35rem}.ops .checklist li+li{margin-top:.65rem}
.ops .checklist article{background:#f5f9f8}.ops .checklist li::marker{font-weight:bold;color:#075953}
.ops .observations dt{margin-top:.85rem;color:var(--dim)}.ops .observations dd{margin-top:.15rem}
.ops small{color:var(--dim)}.ops .links{display:flex;gap:.7rem 1.5rem;flex-wrap:wrap}
"""


def safe(value):
    return escape(str(value), quote=True)


def card(profile, row, cameras, model):
    runtime = row.get("runtime") or {}
    key = profile == "aikey"
    connected = runtime.get("connected" if key else "control_connected")
    badge, state = {True: ("yes", "Connected"), False: ("no", "Disconnected")}.get(
        connected, ("unknown", "Not observed"))
    title = "AI Key" if key else ("AI Port" + (" · " + profile[7:] if ":" in profile else ""))
    fields = []
    if key:
        fields.append(("Saved caption model", model or "Not configured"))
        fields.append(("Search connection", {True: "Connected", False: "Disconnected"}.get(
            runtime.get("search_connected"), "Not observed")))
    else:
        fields.append(("Saved camera assignments", " · ".join(cameras) if cameras else
                       ("None configured" if cameras == [] else "Inventory unavailable")))
        fields.append(("Active streams", runtime.get("active_streams")))
    fields.append(("Saved settings vs. startup", {True: "Matches startup file", False: "Different from startup file"}.get(
        row.get("saved_revision_matches_runtime_startup"), "No comparison available")))
    details = "".join(f"<dt>{k}</dt><dd>{safe(v if v is not None else 'Not observed')}</dd>" for k, v in fields)
    observed = row.get("observed_at")
    return (f"<article class='device'><div class='device-head'><span class='eyebrow'>"
            f"{'Processor' if key else 'Camera bridge'}</span><span class='badge {badge}'>{state}</span></div>"
            f"<h3>{safe(title)}</h3><dl>{details}</dl><small>"
            + ("Observed " + safe(observed) if observed else "No runtime timestamp available") + "</small>"
            + ("<p>Per-camera activity is not reported by the AI Key.</p>" if key else
               f"<p><a href='/management/ports/{safe(profile)}/activity'>View camera activity</a></p>")
            + "</article>")


def setup_checklist(key_attached, saved_model, inventory):
    """Describe only the inputs already observed for this authenticated overview."""
    if not key_attached:
        profile = "No Key attached to this console. An existing installation may still be present."
    elif saved_model is None:
        profile = "Key attached; saved settings unknown. Check the private configuration mount."
    else:
        profile = f"Confirmed in saved configuration · caption model: {safe(saved_model)}. Model availability is not tested."
    if inventory is None:
        cameras = "Unknown · no current validated inventory. Do not assume there are no cameras."
    else:
        count = len(inventory["cameras"])
        cameras = (f"Confirmed in inventory · {count} camera{'s' if count != 1 else ''} reported "
                   f"by Protect {safe(inventory['protect_version'])}. Visibility is not camera permission.")
    return ("<section class='workspace checklist' id='key-setup' aria-labelledby='setup-title'>"
            "<span class='eyebrow'>Installation guide / Read-only</span><h2 id='setup-title'>Key setup checklist</h2>"
            "<p>Choose the path that matches your installation, not just what this console can see.</p>"
            "<div class='fleet'><article><span class='eyebrow'>New installation</span><h3>Prepare a new Key</h3>"
            "<ol><li>For Docker, choose an unused Compose project. For Apple Container on Apple silicon, choose a new container name and a separate state directory. In either case, verify the management port is free. "
            "If the state directory already exists, stop and inspect it.</li>"
            "<li>Use the existing first-run preparation workflow with the verified controller fingerprint "
            "and your chosen vision model. See the "
            "<a href='https://github.com/Olli0103/unifi-protect-local-ai/blob/main/docs/first-run.md' "
            "referrerpolicy='no-referrer'>Key first-run guide on GitHub</a>.</li>"
            "<li>Complete local trust and readiness checks before starting the Key. "
            "Review camera scope, provider destination and cost before allowing processing.</li></ol></article>"
            "<article><span class='eyebrow'>Existing installation</span><h3>Keep your current Key</h3>"
            "<ol><li>Identify the existing Docker project or Apple Container instance and its persistent state directory. "
            "Do not run first-run preparation or start a second copy of this identity.</li>"
            "<li>Check your backup and attach the existing configuration to this console. "
            "A staged copy is not the live state directory.</li>"
            "<li>Compare saved settings with <a href='/runtime-status'>runtime observations</a> "
            "before planning a change. Keep the existing identity and trust files.</li></ol></article></div>"
            "<h3>What this console can confirm</h3><dl class='observations'><dt>Key profile</dt>"
            f"<dd>{profile}</dd><dt>Camera inventory</dt><dd>{cameras}</dd>"
            "<dt>First Protect result</dt><dd>Unknown here. Verify the expected result on the actual event in Protect. "
            "A connected device or a saved model is not a result.</dd></dl>"
            "<p><small>This checklist does not create files, change settings, start services or adopt a Key.</small></p></section>")


async def overview(site, request):
    from .control_site import _page
    if not site._session(request):
        raise web.HTTPSeeOther("/login")
    profiles = list(site._backup_profiles())
    rows = await asyncio.gather(*(site.admin_api.runtime_view(p) for p in profiles))
    names = {}
    inventory = None
    saved_model = None
    if site.inventory_loader is not None:
        try:
            inventory = inventory_view(await site.inventory_snapshot(), {})
            names = {c["mac"]: c["name"] or c["model"] or c["mac"] for c in inventory["cameras"]}
        except (InventoryError, OSError, ValueError, ClientError, TimeoutError):
            pass
    devices = []
    for p, row in zip(profiles, rows, strict=True):
        cameras = model = None
        try:
            if p == "aikey":
                saved_model = model = site.aikey.role_models()["caption"]["model"]
            else:
                cameras = [names.get(mac, mac) for mac in sorted(site.aiports[p].configured_camera_macs())]
        except (ConfigurationStoreError, AiPortConfigurationError, OSError):
            model = "Unavailable"
        devices.append(card(p, row, cameras, model))
    if not site._session(request):
        raise web.HTTPSeeOther("/login")
    stats = (("Configured profiles", len(profiles)), ("AI Ports", len(site.aiports)),
             ("Runtime reports", sum(row.get("observation") == "runtime_health" for row in rows)))
    return _page("Fleet overview", "<div class='ops'><header class='mast'><span>Local AI / Operations</span>"
        "<a href='/'>Settings</a></header><div class='hero'><span class='eyebrow'>Management console</span>"
        "<h1>Fleet overview</h1><p>Monitor Protect connections, inspect camera assignments and manage the models behind your devices.</p>"
        "<dl class='stats'>" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in stats) +
        "</dl></div><p><a href='#key-setup'>Setting up a Key? Open the setup checklist ↓</a></p><div class='bar'><h2>Devices</h2><a href='/management'>Refresh observations</a></div>"
        "<div class='fleet'>" + "".join(devices) + "</div><section class='workspace'><span class='eyebrow'>Model workspace</span>"
        "<h2>Caption configuration</h2><p>Preview a model change, inspect the provider catalog or send a synthetic image. "
        "Saving a selection does not restart a device.</p>" +
        ("<a class='jump' href='/management/models'>Manage caption model →</a>" if site.aikey else
         "<p>No AI Key profile attached.</p>") + "</section>" + setup_checklist(site.aikey is not None, saved_model, inventory) + "<nav class='links' aria-label='Operations'>"
        "<a href='/devices'>Device setup</a><a href='/runtime-status'>Runtime details</a>"
        "<a href='/processing'>Processing &amp; budgets</a><a href='/diagnostics'>Diagnostics</a></nav></div>",
        extra_style=STYLE)
