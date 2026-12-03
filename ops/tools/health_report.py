"""Report the Key's /healthz fields that matter for the vision-stack deployment."""
import json
import ssl
import urllib.request

# The listener on 8080 serves the Key's own device certificate; pin that exact
# certificate as the trust anchor instead of waiving verification.
DEVICE_CERT = "/srv/aikey/deploy/state/key5/state/device.crt"
ctx = ssl.create_default_context(cafile=DEVICE_CERT)
ctx.check_hostname = False               # the device cert's CN is not the bind address
with urllib.request.urlopen("https://192.168.60.5:8080/healthz", context=ctx, timeout=15) as r:
    d = json.loads(r.read())

dev = d.get("device", {})
search = d.get("search", {})
worker = d.get("worker", {})
print("device    : adopted=%s connected=%s connections=%s last_error=%s"
      % (dev.get("adopted"), dev.get("connected"), dev.get("connections"), dev.get("last_error")))
print("search    : connected=%s profile=%s queries=%s session_queries=%s last_error=%s"
      % (search.get("connected"), search.get("profile"), search.get("queries"),
         search.get("session_queries"), search.get("last_error")))
print("session enc: revision=%s" % (search.get("session_encoder_revision") or "")[:16])
print("clip enc  : revision=%s fingerprint=%s"
      % ((search.get("encoder_revision") or "")[:12],
         (search.get("encoder_profile_fingerprint") or "")[:12]))
print("ram_tags  : %s" % worker.get("ram_tagging"))
print("captions  : admitted=%s budget_remaining=%s"
      % (worker.get("captions", {}).get("admitted"),
         worker.get("caption_policy", {}).get("budget", {}).get("remaining_reservations")))
print("cameras   : %s" % d.get("camera_registry"))
print("compat    : %s" % d.get("native_compatibility"))
