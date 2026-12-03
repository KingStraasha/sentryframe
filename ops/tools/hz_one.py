"""One /healthz read for the tag watcher. Runs on CT112 inside the appliance."""
import json
import ssl
import urllib.request

DEVICE_CERT = "/srv/aikey/deploy/state/key5/state/device.crt"

ctx = ssl.create_default_context(cafile=DEVICE_CERT)
ctx.check_hostname = False                      # cert is pinned by CA file, CN is not the bind IP
with urllib.request.urlopen("https://192.168.60.5:8080/healthz", context=ctx, timeout=10) as r:
    d = json.loads(r.read())
w = d.get("worker", {})
print(json.dumps({
    "adopted": d.get("device", {}).get("adopted"),
    "connected": d.get("device", {}).get("connected"),
    "ram_tagging": w.get("ram_tagging"),
    "captions_admitted": w.get("captions", {}).get("admitted"),
    "search_connected": d.get("search", {}).get("connected"),
}))
