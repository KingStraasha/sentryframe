# Local AI Processor for UniFi Protect

[![Security and quality](https://github.com/Olli0103/unifi-protect-local-ai/actions/workflows/security.yml/badge.svg)](https://github.com/Olli0103/unifi-protect-local-ai/actions/workflows/security.yml)
[![Container installation](https://github.com/Olli0103/unifi-protect-local-ai/actions/workflows/container-install.yml/badge.svg)](https://github.com/Olli0103/unifi-protect-local-ai/actions/workflows/container-install.yml)

Run an independent AI processor alongside UniFi Protect, with your choice of
local or hosted inference providers. The project implements experimental AI Key
and AI Port compatibility profiles. It is unofficial and is not affiliated with
or endorsed by Ubiquiti. No vendor firmware or model weights are included.

## Status and compatibility

The first signed experimental alpha, [**0.1.0a1**](https://github.com/Olli0103/unifi-protect-local-ai/releases/tag/v0.1.0a1),
was published on **16 November 2026**. Its 25 release assets include the wheel,
source distribution, corresponding-source archive, notices, inventories,
checksums and Sigstore bundles. Read the [alpha delivery and verification record](docs/alpha-release.md)
for the exact source, manifest hash and image references.

**There is no stable release or supported release line.** The native AMD64/ARM64
AI Key and AI Port images are built and signed, but remain **private**: this is
not an anonymously pullable container release. Use the source-build deployment
paths below unless you have authorized registry access. No PyPI publication is
provided; do not assume a similarly named package belongs to this project.

Native observations cover selected Protect 7.3.x versions, including 7.3.74,
with different results per feature and profile. They do not establish support
for every controller, camera, firmware or network layout. Full feature parity,
recognition quality, independent first-install acceptance and sustained-operation
qualification remain open. Read the [compatibility matrix](docs/evidence/compatibility-matrix.md)
and [known limitations](docs/compatibility.md) before connecting a device.

| Profile | What it does | Deployment path |
| --- | --- | --- |
| AI Key | Processes controller-requested descriptions and optional search/recognition tasks | [Linux / Docker Compose](docs/nas-deployment.md), [Apple container](docs/apple-container.md) |
| AI Port | Presents a separate processor identity for paired camera streams and explicitly configured detectors | [AI Port Linux installation](docs/aiport-install.md), [networking reference](docs/aiport-nas-compose.md) |
| Control site | Authenticated local setup, provider/model settings, camera scope and reviewed configuration changes | [Operator workflows](docs/device-workflows.md), [control-site reference](docs/control-site.md) |

AI Key and AI Port are separate identities and configurations, not interchangeable
startup modes. ONVIF metadata planning exists; working ONVIF ingest, PTZ and
recording control are not implemented.

## Install and deploy

Start with the [deployment guide](docs/deployment.md). Verify downloaded alpha
assets using the [release procedure](docs/releasing.md#verify-before-installation).
The deployment guide covers source selection,
requirements, a non-container AI Key installation, trust, adoption, verification,
updates and rollback. It also links the Docker, AI Port and Apple-specific paths.

For a fresh Linux installation with a verified image and no checkout, use the
[release-directory Key and management recipe](docs/release-directory-install.md).

You need Python 3.12+ for a host install (3.12.x is tested; 3.13 is exploratory),
a trusted private network, persistent
private storage, independently verified controller TLS trust and an explicitly
chosen vision-capable model. Linux containers support AMD64 and ARM64 builds.
Optional detectors, speech, face recognition and search need additional models
or services. They are not installed or enabled by the base image.

**Controller TLS compatibility:** In a [Protect 7.4.114 field comparison](https://github.com/Olli0103/unifi-protect-local-ai/issues/398#issuecomment-7440634954),
both runtimes contacted the same control endpoint and matched the imported
fingerprint. The controller presented an X.509 v1 certificate without Basic
Constraints. The tests used the same project revision, not the released wheel.

| Runtime | OpenSSL | Result on this controller |
| --- | --- | --- |
| CPython 3.12.16 | 3.0.22 | TLS 1.3 succeeded. The controller then returned HTTP 401 for the unadopted test identity. |
| CPython 3.13.5 | 3.5.6 | Strict verification rejected the handshake before HTTP (`ControllerTLSInvalidCA`). |

For this controller, the first combination also connected with the adopted
identity. This is not a general Python version limit: both OpenSSL and the
default verification flags differed. If you see a certificate error (the
0.1.0a1 wheel reports `ClientConnectorCertificateError`), record the Python
and OpenSSL versions used by the service and check the certificate for the
**control** endpoint, not the web UI. Verify any changed fingerprint
independently. Keep certificate and hostname verification and the pin enabled;
a matching fingerprint alone does not establish a valid TLS connection.

**Before adoption:** In the [7.4.114 trial](https://github.com/Olli0103/unifi-protect-local-ai/issues/398),
the new Key repeatedly logged `Control connection failed (ContractError)` before
adoption. The operator adopted it through the normal Protect interface and then
confirmed both `adopted: true` and `connected: true`. The message alone does
not establish that adoption failed or succeeded. If it persists after adoption,
or the diagnostic names a certificate error, investigate the control connection
rather than treating it as a normal startup retry.

The service can receive camera media and send it to the configured provider.
Use a local model server if you want to keep inference within your network;
verify that it does not forward requests elsewhere. Hosted services may charge
for requests and retain data under their own policies. No provider fallback is
enabled automatically. See [provider configuration](docs/providers.md).

Try the credentials-free [synthetic control-site demo](docs/synthetic-demo.md)
if you want to inspect the interface before configuring a controller. Its data
is fictional and it cannot adopt devices or run real inference.

## Run the local lab

The lab uses synthetic loopback controller, media, model and embedding services.
It does not contact Protect or send images to an external model.

```sh
git clone https://github.com/Olli0103/unifi-protect-local-ai.git
cd unifi-protect-local-ai
python3 -m venv .venv
.venv/bin/python -m pip install '.[dev,database]'
.venv/bin/local-aikey lab --output lab-results.json
.venv/bin/python -m pytest -q
```

This exercises real local TLS, HTTP and WebSocket paths with synthetic responses.
A passing lab is not native adoption, detection-quality or end-user acceptance.

## Capabilities and current limits

| Area | Available implementation | Important limit |
| --- | --- | --- |
| Management | Persistent identity, TLS management, adoption/control, discovery options | Controller-version and network-layout dependent |
| Vision | OpenAI Responses, Anthropic Messages, Ollama and OpenAI-compatible providers | Explicit model/endpoint required; quality is model and scene dependent |
| AI Port detection | Camera-isolated stream handling, object/zone tracking, optional local/API detection | Pairing stays in Protect; capacity depends on actual stream dimensions |
| Search | E5, CLIP and hybrid-search paths with separate profile/model contracts | Matching database extensions, model space and credential synchronization required |
| Speech, faces and plates | Optional model services, camera scopes and enrollment controls | Not enabled by default; native parity and quality are not blanket-qualified |
| Administration | Authenticated setup, revision-bound review/save, maintenance and reconciliation flows | A saved setting is not evidence that a running device has loaded it |
| Installation | Native Linux AMD64/ARM64 image CI, source/package checks | CI fixtures do not prove every NAS OS or Apple runtime works |

A successful callback does not prove that Protect indexed or displayed its result.
Verify the original camera/event in Protect after refresh. Adoption, persistent
results, search, restart recovery and quality are separate acceptance steps.

## Documentation

- [Documentation index](docs/README.md)
- [Deployment and first connection](docs/deployment.md)
- [Provider configuration](docs/providers.md)
- [Control site](docs/control-site.md) and [operator workflows](docs/device-workflows.md)
- [Updates, pause, uninstall and restore](docs/uninstall-restore.md)
- [Compatibility and dated evidence](docs/evidence/README.md)
- [Roadmap](PLAN.md), [changelog](CHANGELOG.md) and [open issues](https://github.com/Olli0103/unifi-protect-local-ai/issues)
- [Contributing](CONTRIBUTING.md), [maintenance](MAINTAINERS.md) and [security policy](SECURITY.md)

Project-authored code is licensed under [Apache-2.0](LICENSE). Third-party code,
images and models retain their own terms. Public binary/image publication has
separate [release-readiness requirements](docs/legal/release-readiness.md);
this README does not approve a release or firmware/model redistribution.

## Community contributors

- [@KingStraasha](https://github.com/KingStraasha) contributed the [original opt-in for unverified Protect versions](https://github.com/Olli0103/unifi-protect-local-ai/pull/348) and shared a [field report on captions and speech-to-text with Protect 7.4.112](https://github.com/Olli0103/unifi-protect-local-ai/issues/347).
- [@carlosduque-incoxe](https://github.com/carlosduque-incoxe) submitted [four patches through issue comments](https://github.com/Olli0103/unifi-protect-local-ai/pull/337): recovery journaling, camera lifecycle handling, Spanish search filters, and compatibility reporting.

## Support the project

If you find this project useful, consider starring the repository or supporting
its development via [GitHub Sponsors](https://github.com/sponsors/Olli0103).

## Star history

[![Star history for unifi-protect-local-ai](https://api.star-history.com/svg?repos=Olli0103/unifi-protect-local-ai&type=Date)](https://star-history.com/#Olli0103/unifi-protect-local-ai&Date)
