# AI Port compatibility matrix

<!-- Generated from aiport-compatibility-manifest.json (ai-port/2026-12-01.1). Run `python tests/test_aiport_compatibility_manifest.py --write`; do not edit by hand. -->

Manifest `ai-port/2026-12-01.1` for the `ai-port` profile, based on commit `68b0e30`. AI Port profile only; identity and state are separate from the AI Key manifest. Statuses describe this repository's behavior, not vendor parity. See issues #6 and #28.

- `native-verified`: Observed on a live Protect controller; see the per-version live results. Applies only to those versions and conditions.
- `fixture-tested`: Implemented and covered by synthetic tests; native behavior is not individually verified.
- `implemented`: Code exists without a dedicated synthetic test.
- `unsupported`: Not provided by this build. The per-feature rejection field describes whether it is rejected, disabled, empty, ignored or simply unavailable.
- `needs_evidence`: The native contract or behavior is not established; nothing may be claimed.

Live columns show each live trial separately. `indirect` means the behavior was necessarily exercised by another verified workflow but not individually recorded. Static references are source inspection of other versions and never count as native evidence.

| Feature | Status | Live 7.3.60 | Live 7.3.74 | Live 7.4.96 | Static references | Activation |
| --- | --- | --- | --- | --- | --- | --- |
| **adoption** | |  |  |  | | |
| `adoption.separate_identity`: Separate AI Port identity (model aiport, UVC AI Port, sysid 0xa5f1) shown beside the AI Key | native-verified | native-verified | — | — | Protect 7.2.105 | default |
| `adoption.existing_reconnect`: Reconnect of an existing adoption with the stored certificate | native-verified | native-verified | native-verified | — | — | default |
| `adoption.factory_enrollment`: First management enrollment under the bounded factory_enrollment_until window (POST /api/1.2/manage) | native-verified | — | native-verified | native-verified | — | explicit_opt_in |
| `adoption.management_login`: Device HTTPS login and cookie session surface | unsupported | — | — | — | Protect 7.2.105 | default |
| **control** | |  |  |  | | |
| `control.hello_param_agreement`: ubnt_avclient_hello and parameter agreement over the pinned secure_transfer WebSocket | native-verified | native-verified | native-verified | — | Protect 7.2.105 | default |
| `control.get_stream_list`: GetStreamList answered from the ingress stream list (empty when passive) | native-verified | native-verified | — | — | Protect 7.2.105 | default |
| `control.ui_stream_control`: UiStreamControl start/stop for Protect-adopted camera pairing with controller-source RTSP | native-verified | native-verified | — | — | Protect 7.2.105 | explicit_opt_in |
| `control.onvif_stream_control`: OnvifStreamControl for ONVIF camera streams | unsupported | — | — | — | Protect 7.2.105 | default |
| `control.reset_aiport_streams`: ResetAIPortStreams closes the decoder and replies with status 0 | fixture-tested | indirect | — | — | Protect 7.2.105 | explicit_opt_in |
| `control.provisioning_settings`: Minimal provisioning replies: ChangeVideoSettings, ChangeIspSettings, StopService ssh, sound/LED and timezone settings | native-verified | native-verified | — | — | Protect 7.2.105 | explicit_opt_in |
| `control.update_username_password`: UpdateUsernamePassword persists a private SHA-512 crypt hash before the reply | native-verified | native-verified | native-verified | indirect | Protect 7.2.105 | default |
| `control.update_face_db_request`: UpdateFaceDBRequest | unsupported | — | — | — | Protect 7.2.105 | default |
| `control.update_firmware_request`: UpdateFirmwareRequest | unsupported | — | — | — | Protect 7.2.105 | default |
| **events** | |  |  |  | | |
| `events.aiport_status`: EventAIPortStatus streaming and readiness flags per camera | fixture-tested | indirect | — | — | Protect 7.2.105 | explicit_opt_in |
| `events.smart_detect_settings`: ChangeSmartDetectSettings: validated one-camera policy acknowledged, others refused | native-verified | native-verified | — | — | Protect 7.2.105 | explicit_opt_in |
| `events.smart_detect_event`: EventSmartDetect enter and leave reaching the original camera timeline | native-verified | native-verified | — | — | Protect 7.2.105 | explicit_opt_in |
| `events.smart_zones`: Primary smart zone parsing and conservative whole-box overlap gate | fixture-tested | indirect | — | — | Protect 7.2.105 | explicit_opt_in |
| **lifecycle** | |  |  |  | | |
| `lifecycle.stream_capacity_budget`: Ten-point per-instance stream capacity budget from stream dimensions | fixture-tested | — | — | — | vendor docs | explicit_opt_in |
| **onvif** | |  |  |  | | |
| `onvif.metadata_catalog`: Private ONVIF reference catalog (metadata and credential references only) | fixture-tested | — | — | — | vendor docs | explicit_opt_in |
| `onvif.ingest`: ONVIF RTSP/ONVIF stream ingest and detection | unsupported | — | — | — | vendor docs | default |
| `onvif.ptz`: ONVIF PTZ pass-through | unsupported | — | — | — | vendor docs | default |
| `onvif.edge_recording`: ONVIF edge recording and playback association | unsupported | — | — | — | vendor docs | default |

## Missing evidence

- `adoption.separate_identity`: Identity collision behavior when several AI Port instances run on one host
- `adoption.existing_reconnect`: Reconnect after a controller restart or a controller upgrade
- `adoption.factory_enrollment`: Fresh enrollment on 7.3.60, which was not observed
- `adoption.factory_enrollment`: Native HTTPS login was not originated on 7.4.96 and stays needs_observation
- `adoption.management_login`: Whether any controller version still sends the login request
- `control.hello_param_agreement`: Close code 1000 reconnect cause is unexplained
- `control.get_stream_list`: Stream list content for multi-camera pairing
- `control.ui_stream_control`: Pairing on Protect versions other than 7.3.60
- `control.ui_stream_control`: Durable multi-camera streaming and all-camera pairing
- `control.ui_stream_control`: ONVIF cameras, whose control command may differ
- `control.onvif_stream_control`: Payload field names and semantics
- `control.onvif_stream_control`: Whether Protect sends it instead of UiStreamControl for ONVIF cameras
- `control.onvif_stream_control`: Which side supplies the stream and on which port
- `control.onvif_stream_control`: Credential handling for the ONVIF camera
- `control.reset_aiport_streams`: Whether Protect processed the reply
- `control.reset_aiport_streams`: Why no new UiStreamControl followed the reset
- `control.provisioning_settings`: One unclassified control request remained after the settings sequence
- `control.update_username_password`: Native HTTPS login with the rotated credential
- `control.update_face_db_request`: How Protect handles the unsupported reply
- `control.update_face_db_request`: A face database contract
- `control.update_firmware_request`: Protect behavior after the refusal
- `events.aiport_status`: Protect gave no acknowledgement that it processed the event
- `events.smart_detect_settings`: Person reverification: Protect requested it while its Person control appeared off
- `events.smart_detect_settings`: Sensitivity mapping
- `events.smart_detect_settings`: Policies for vehicle, animal and package classes on a live camera
- `events.smart_detect_event`: Live-track moving updates and their saved class
- `events.smart_detect_event`: Consistent Person-class filtering and search indexing (an earlier Camera A trial returned zero Person results while a later three-camera live trial showed Person results on one camera after reload)
- `events.smart_detect_event`: Event delivery from the other two cameras in the three-camera trial
- `events.smart_detect_event`: Alarm delivery
- `events.smart_detect_event`: Durable multi-camera operation
- `events.smart_zones`: Native zone enforcement acceptance
- `events.smart_zones`: The 90% overlap threshold is an inference, not a confirmed Protect rule
- `lifecycle.stream_capacity_budget`: Measured resource limits and the vendor per-source limits on this implementation
- `onvif.metadata_catalog`: Any native use of the stored references
- `onvif.ingest`: Native ONVIF pairing contract
- `onvif.ingest`: ONVIF transport and any additional listeners
- `onvif.ingest`: Whether a software AI Port may mix ONVIF and Protect cameras
- `onvif.ptz`: Supported PTZ axes and the native command path
- `onvif.edge_recording`: Native recording behavior
- `onvif.edge_recording`: Actual storage and the original-camera timeline association

## Refused or unsupported behavior

- `adoption.management_login`: The experimental login routes were retired and return 404; Protect 7.4.96 enrollment used manage, not login.
- `control.onvif_stream_control`: Refused with 501 stream_ingest_unavailable; the payload is never echoed or retained.
- `control.update_face_db_request`: Refused with 501 face_database_unavailable; the URI is never fetched or echoed.
- `control.update_firmware_request`: Refused with 501 firmware_update_unsupported; the download link is never fetched or echoed.
- `onvif.ingest`: The admin status reports ingest, ptz and recording as not_implemented, and OnvifStreamControl is refused with 501 stream_ingest_unavailable.
- `onvif.ptz`: The admin status reports ingest, ptz and recording as not_implemented, and OnvifStreamControl is refused with 501 stream_ingest_unavailable.
- `onvif.edge_recording`: The admin status reports ingest, ptz and recording as not_implemented, and OnvifStreamControl is refused with 501 stream_ingest_unavailable.

## Contradictions and stale records

- **A1** (vendor_vs_unproven_transport): The vendor FAQ forbids mixing ONVIF and Protect cameras on one AI Port, while the ONVIF transport, command payload and extra listeners of this profile are unproven. Resolution: The planner keeps the sources separate. ONVIF ingest, PTZ and recording stay unsupported until a native contract is observed.
- **A2** (native_result_mismatch): On Protect 7.3.60, an earlier Camera A recorded-event trial produced a Smart card on the original timeline while the Person filter returned zero results and subscription updates carried smartDetectTypes: []. A later three-camera live-detector trial showed new Person results for one paired G3 Instant after a full page reload, linked to original-camera playback, without proving the other two cameras or repeatability. Resolution: events.smart_detect_event is native-verified only for enter/leave timeline appearance (and that single-camera post-reload observation); consistent Person indexing, moving updates, alarms and multi-camera durability stay in missing_evidence.

## Experimental activation during live trials

Every live trial must record each experimental activation below that was in effect, with the exact Protect version, camera family and permit ID. A capability flag or UI toggle is configuration, not acceptance evidence.

- `aiport-live-protect-7.3.60`: `diagnostic_hello_until`: bounded window, then removed and the candidate restarted passively.
- `aiport-live-protect-7.3.60`: `paired_stream`: one exact camera for the stability trial; other trials used expiring diagnostics.
- `aiport-live-protect-7.3.60`: `diagnostic_event_until (recorded-event probe)`: one-use permit consumed per trial.
- `aiport-live-protect-7.3.74`: `factory_enrollment_until`: enabled for a bounded window, then removed.
- `aiport-live-protect-7.4.96`: `factory_enrollment_until`: ten-minute enrollment window on two fresh identities in sequence.

## Remaining native tests for the integration owner

- **P1** (`control.onvif_stream_control`, `onvif.ingest`): On an isolated setup, pair one ONVIF camera to the candidate and record only counts and field-name shapes: whether Protect sends OnvifStreamControl or UiStreamControl, which fields it carries and which side supplies the stream. Record no addresses, credentials or media.
- **P2** (`adoption.factory_enrollment`, `adoption.existing_reconnect`): Repeat fresh enrollment and a restart reconnect on the current Protect version and on 7.3.60 if a console is available. Keep failures.
- **P3** (`events.smart_detect_event`, `events.smart_detect_settings`): Trigger one controlled event and read back the original timeline, the Person filter, a non-dispatching test alarm and the stored description.
