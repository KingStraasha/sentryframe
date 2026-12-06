# Apple Container: first passive Port startup, 5 December 2026

**Passed through local HTTPS readiness, not adoption.** The previous Apple
[CLI smoke](apple-alpha-cli-20261204.md) stopped at help. The reconciliation
guide assumed prepared slot state. The [first Port walkthrough](../apple-port-first.md)
closes the gap between those two boundaries without changing runtime code.

- Apple Container 1.6.1, previously built local alpha Port, index
  `sha256:ca9f5374affb6cf591755fe962a4e4d0170f034c1d29341762456ccb21d19fec`;
  inspected linux/arm64 variant matched the December 4 receipt:
  `sha256:77907b6fae580614f6bde113b03f6117c2ef9788a38cc4ce72e981c1db8af7ed`.
  No registry pull, builder, or published-release claim.
- The documented Bash blocks ran from outside the checkout with no host Python.
  An intentionally mismatched index digest exited before state creation.
- Provisioning returned `created`, then `verified_existing` for the same
  slot. In the first trial the generated state directory had mode 0700 and
  its five files mode 0600. The fabricated controller certificate was used
  only as fixture trust, not as evidence of real controller identity.
- The default Port service ran with network none, guest loopback bind and no
  published ports. The guest probe verified loopback was its sole interface,
  pinned the generated device certificate and received HTTPS 200 on
  `/healthz`: service `aiport-candidate`, adopted / adoption_pending /
  control_connected all false; active and decoded streams both zero.
- Both test service guests were stopped and deleted; both generated fixture
  directories were discarded. No production state, controller, pairing,
  enrollment window, camera, model, or Key was used. This is not a LAN,
  adoption, native result, reboot, upgrade, or public-download qualification.
