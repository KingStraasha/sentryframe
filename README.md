# SentryFrame

[![Security and quality](https://github.com/Olli0103/sentryframe/actions/workflows/security.yml/badge.svg)](https://github.com/Olli0103/sentryframe/actions/workflows/security.yml)
[![Container installation](https://github.com/Olli0103/sentryframe/actions/workflows/container-install.yml/badge.svg)](https://github.com/Olli0103/sentryframe/actions/workflows/container-install.yml)

**Independent AI for UniFi Protect.** Run it with a model you choose.
Use the experimental AI Key profile for event descriptions, or AI Port for
paired-camera streams and configured detectors. Manage both from a local web
interface. The project is unofficial and includes no vendor firmware or model weights.

[**Download the beta**](https://github.com/Olli0103/sentryframe/releases/tag/v0.1.0b3)
· [Install and deploy](#install-and-deploy)
· [Management screenshots](#management-in-the-browser)
· [Compatibility](docs/compatibility.md)

## Management in the browser

![Management fleet overview showing one configured AI Key and its observed runtime status](https://raw.githubusercontent.com/Olli0103/sentryframe/42cd1083f88b45fb1bd0b85dfb0f9ae435d8cd59/fleet-overview.png)

*Fleet overview: see configured profiles and distinguish saved settings from
observed runtime state. Screenshots are from the actual interface with fictional
data; no Protect controller or inference provider was contacted.*

<details>
<summary>First-run AI Key setup and caption model screens</summary>

### First-run AI Key setup

The [authenticated setup wizard](docs/first-run.md#authenticated-browser-preparation)
prepares a fresh private configuration. It does not start or adopt the Key.

![First-run AI Key setup form with example controller and model configuration](https://raw.githubusercontent.com/Olli0103/sentryframe/42cd1083f88b45fb1bd0b85dfb0f9ae435d8cd59/first-run-ai-key.png)

### Caption model

The [control site](docs/control-site.md) separates previewing a model change
from saving it and from running a synthetic test.

![Caption model workspace showing the saved model and separate preview and catalog actions](https://raw.githubusercontent.com/Olli0103/sentryframe/42cd1083f88b45fb1bd0b85dfb0f9ae435d8cd59/caption-model.png)

</details>

## Install and deploy

| I want to… | Start here |
| --- | --- |
| Install the public Python beta | [Verify and install the released beta wheel](docs/releasing.md#install-the-verified-python-beta), then [prepare a fresh AI Key](docs/deployment.md#2-prepare-a-fresh-ai-key). |
| Set up an AI Key with containers | [Linux / NAS Docker Compose](docs/nas-first-run.md) or [Apple Container](docs/apple-container.md). |
| Set up an AI Port | [Linux Docker](docs/aiport-install.md) or [Apple Container](docs/apple-port-first.md). AI Key and AI Port use separate identities and state. |
| Try the interface without connecting Protect | [Read-only synthetic demo](docs/synthetic-demo.md). It needs no credentials and cannot adopt devices or run inference. |

**The public beta is a Python prerelease, not a container release.** There is no
stable release or official PyPI package. Build containers from reviewed source
unless you already have access to a verified image. The
[checkout-free Linux management recipe](docs/release-directory-install.md)
requires such an image. The earlier signed alpha and its private image
references are documented in the [alpha verification record](docs/alpha-release.md).

For a host install you need Python 3.12+ (3.12.x is tested; 3.13 is exploratory),
a trusted private network, persistent private storage, independently verified
controller TLS trust and a vision-capable model you explicitly select. Optional
detectors, speech, face recognition and search need additional models or
services; the base image does not enable them.

**Controller TLS compatibility:** In a [Protect 7.4.114 field comparison](https://github.com/Olli0103/sentryframe/issues/398#issuecomment-7440634954),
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

**Before adoption:** In the [7.4.114 trial](https://github.com/Olli0103/sentryframe/issues/398),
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

## Status and compatibility

Selected Protect 7.3.x and 7.4.x builds have feature-specific observations in the
[AI Key matrix](docs/evidence/compatibility-matrix.md) and
[AI Port matrix](docs/evidence/aiport-compatibility-matrix.md). They do not prove
full parity, recognition quality or compatibility with every camera, controller
or network. AI Port has a scoped ONVIF relay path; general native ONVIF pairing
compatibility, PTZ tracking and recording control are not established. See the
[known limitations](docs/compatibility.md) before connecting a device.

## Run the local lab

The lab uses synthetic loopback controller, media, model and embedding services.
It does not contact Protect or send images to an external model.

```sh
git clone https://github.com/Olli0103/sentryframe.git
cd sentryframe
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
- [Roadmap](PLAN.md), [changelog](CHANGELOG.md) and [open issues](https://github.com/Olli0103/sentryframe/issues)
- [Contributing](CONTRIBUTING.md), [maintenance](MAINTAINERS.md) and [security policy](SECURITY.md)

Project-authored code is licensed under [Apache-2.0](LICENSE). Third-party code,
images and models retain their own terms. Public binary/image publication has
separate [release-readiness requirements](docs/legal/release-readiness.md);
this README does not approve a release or firmware/model redistribution.

## Community contributors

- [@KingStraasha](https://github.com/KingStraasha) contributed the [original opt-in for unverified Protect versions](https://github.com/Olli0103/sentryframe/pull/348) and shared a [field report on captions and speech-to-text with Protect 7.4.112](https://github.com/Olli0103/sentryframe/issues/347).
- [@carlosduque-incoxe](https://github.com/carlosduque-incoxe) submitted [four patches through issue comments](https://github.com/Olli0103/sentryframe/pull/337): recovery journaling, camera lifecycle handling, Spanish search filters, and compatibility reporting.

## Support the project

If you find this project useful, consider starring the repository or supporting
its development via [GitHub Sponsors](https://github.com/sponsors/Olli0103).

## Star history

[![Star history for SentryFrame](https://api.star-history.com/svg?repos=Olli0103/sentryframe&type=Date)](https://star-history.com/#Olli0103/sentryframe&Date)
