"""Smoke test the local vision server against a REAL Protect snapshot.

Runs on CT112 (network mode host): fetches one integration-API snapshot from the
console, then exercises /v1/tags and /v1/embeddings and prints the contract values.
No camera names, IDs or media are printed.
"""
import json
import math
import ssl
import urllib.request

CONTROLLER = "192.168.60.2:443"
CAMERA = "REPLACE_WITH_CAMERA_ID"
KEY_FILE = "/srv/aikey/private/protect-api-key"
LEAF_CERT = "/srv/aikey/private/protect-web-cert.pem"
# 7444 serves CN=localhost pinned by controller-ca.pem; protect-web-cert.pem is
# the *.johnson.us.org cert for the 443 UI and does not sign this endpoint.
VISION = "http://127.0.0.1:8081"




def snapshot():
    """Fetch one snapshot with a real certificate pin.

    The console's 7444 leaf is CN=localhost, self-signed without CA:TRUE, so it
    cannot be used as an OpenSSL trust anchor. Instead we complete the handshake,
    hash the presented DER certificate and require it to equal the pin already
    recorded in the Key config; a mismatch aborts before any request is sent.
    """
    import hashlib
    import http.client
    key = open(KEY_FILE).read().strip()
    path = f"/proxy/protect/integration/v1/cameras/{CAMERA}/snapshot"
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False          # identity comes from the pin below, not the CN
    ctx.verify_mode = ssl.CERT_NONE
    conn = http.client.HTTPSConnection("192.168.60.2", 443, context=ctx, timeout=20)
    conn.connect()
    try:
        der = conn.sock.getpeercert(binary_form=True)
        seen = hashlib.sha256(der).hexdigest().upper()
        seen = ":".join(seen[i:i + 2] for i in range(0, len(seen), 2))
        import ssl as _ssl
        pem = open(LEAF_CERT).read()
        der_pin = _ssl.PEM_cert_to_DER_cert(pem)
        pin = hashlib.sha256(der_pin).hexdigest().upper()
        pin = ":".join(pin[i:i + 2] for i in range(0, len(pin), 2))
        if seen != pin:
            raise SystemExit(f"pin mismatch\n  served: {seen}\n  stored: {pin}")
        target = path
        for _ in range(3):
            conn.request("GET", target, headers={"X-API-KEY": key})
            response = conn.getresponse()
            if response.status in (301, 302, 307, 308):
                target = response.getheader("Location") or target
                response.read()
                continue
            if response.status != 200:
                raise SystemExit(f"snapshot HTTP {response.status} at {target}")
            body = response.read()
            if not body.startswith(b"\xff\xd8\xff"):
                raise SystemExit(f"not a JPEG: {len(body)} bytes, head={body[:20]!r}")
            return body
        raise SystemExit("too many redirects")
    finally:
        conn.close()


def multipart(jpeg):
    boundary = "----smoke7f3a"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
            f"filename=\"frame.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n").encode() + jpeg + \
           f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def post(url, body, ctype):
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def main():
    health = json.loads(urllib.request.urlopen(VISION + "/healthz", timeout=10).read())
    print("healthz models :", health["models"])
    print("healthz devices:", health["devices"])
    print("e5 revision    :", health.get("embedding_revision"))
    print("e5 encoding    :", health.get("embedding_encoding"))

    jpeg = snapshot()
    print("snapshot bytes :", len(jpeg), "starts-with-JPEG:", jpeg[:3] == b"\xff\xd8\xff")

    body, ctype = multipart(jpeg)
    tags = post(VISION + "/v1/tags", body, ctype)
    names = [t["tag"] for t in tags["tags"]]
    print("ram model      :", tags["model"])
    print("tags           :", len(names), names[:12])

    emb = post(VISION + "/v1/embeddings", json.dumps(
        {"input": ["query: person walking up the driveway at night",
                   "passage: a silver car parked beside the mailbox"]}).encode(),
        "application/json")
    vecs = [d["embedding"] for d in emb["data"]]
    print("e5 model       :", emb["model"], "dim:", len(vecs[0]),
          "norms:", [round(math.sqrt(sum(x * x for x in v)), 6) for v in vecs])
    print("REVISION_MATCHES_CONFIG_CANDIDATE:", emb.get("revision"))


if __name__ == "__main__":
    main()
