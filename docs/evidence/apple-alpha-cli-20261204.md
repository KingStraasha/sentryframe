# Apple container CLI alpha smoke — 4 December 2026

**Result: both local source-build entrypoints passed; neither published image
could be pulled anonymously.** This is a CLI/runtime check, not an installer,
controller or camera test.

The host reported arm64, macOS 27.0.1 (26A434), Apple container client and
server 1.6.1 (aa8d76b). The existing builder was running. No registry login
for GHCR was listed. For **each** [published alpha index](../alpha-release.md#exact-published-subjects),
`container image pull --platform linux/arm64` exited 1: the GHCR token server
issued its own authentication challenge. No credentials were supplied. This is
not a manifest mismatch and not a successful release-image execution.

The fallback used only the tracked build inputs from alpha tag v0.1.0a1
(commit a3da9c21715dade37fbe3a25529fa85fd17dc430), the two unchanged
Dockerfiles, default build options, explicit linux/arm64 and separate local
tags. No source-delivery URL or optional models were included.

| Local image | ARM64 variant digest from Apple image inspect | Default entrypoint help (exit 0) |
| --- | --- | --- |
| AI Key | `sha256:5be2e0d1ee6371974c78464cd903d6eb0cf39293ec07461ee312df6160f4527c` | `usage: local-aikey` |
| AI Port | `sha256:77907b6fae580614f6bde113b03f6117c2ef9788a38cc4ce72e981c1db8af7ed` | `usage: local-aiport-candidate` |

Both images were run using the [isolated CLI procedure](../apple-container.md#try-either-alpha-image-without-deploying-it).
A second disposable invocation per image used Python to check the guest:
both returned Linux, aarch64, UID 10001, and loopback as the sole interface.
No host state mounts, ports, controller, inference, credentials or camera media
were used. No test guests remained afterward. These local digests are receipts,
not distribution references; the test does not qualify adoption, service
startup, updates, or an installed production system.
