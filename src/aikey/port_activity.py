"""Authenticated HTML projection of the sanitized per-port processing snapshot."""
from datetime import datetime, timezone
from html import escape


def _sample_time(stamp, now):
    try:
        sample = datetime.fromisoformat(stamp)
        age = (now - sample).total_seconds()
        if age < 0:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        return "Observation time unavailable"
    label = "Last observed" if age <= 30 else "Stale sample"
    return f"{label}: {sample.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S UTC}"


def _camera(camera):
    title = f"Runtime camera {camera['ordinal']}"
    if camera.get("camera_name"):
        title += " · " + camera["camera_name"]
    def value(key):
        v = camera.get(key)
        if type(v) is bool:
            return "Yes" if v else "No"
        return str(v) if type(v) is int else "Not reported"
    fields = (("Stream active", "stream_active"), ("Full-frame samples", "stream_full_frames"),
              ("Inference attempts", "attempts"), ("Attempts completed without error", "successes"),
              ("Active tracks", "active_tracks"), ("Local event entries", "events_entered"),
              ("API detection errors", "api_failures"))
    return ("<article class='device'><h3>" + escape(title) + "</h3><dl>" +
            "".join(f"<dt>{label}</dt><dd>{value(key)}</dd>" for label, key in fields) +
            "</dl></article>")


def activity_body(row, *, now=None):
    title = "AI Port" + (" · " + row["profile"][7:] if ":" in row["profile"] else "")
    header = ("<div class='ops'><header class='mast'><a href='/management'>Fleet overview</a>"
              f"<a href='/management/ports/{escape(row['profile'], quote=True)}/activity'>Refresh sample</a>"
              "</header><div class='hero'><span class='eyebrow'>" + escape(title) +
              "</span><h1>Camera activity</h1><p>Read-only snapshot from this processor.</p></div>")
    if row["runtime"] is None:
        note = ("No runtime target configured." if row["observation"] == "not_configured"
                else "Runtime observation unavailable.")
        return header + "<p>" + note + " No earlier sample is substituted.</p></div>"
    cameras = row["runtime"]["cameras"]
    stamp = _sample_time(row.get("observed_at"), now or datetime.now(timezone.utc))
    content = ("<div class='fleet'>" + "".join(map(_camera, cameras)) + "</div>" if cameras else
               "<p>No camera rows in this sample.</p>" if cameras == [] else
               "<p>This runtime did not report per-camera counters.</p>")
    return (header + "<h2>Runtime sample</h2><p>" + stamp + "</p>" + content +
            "<p>Snapshot only, not a live feed. Refresh for a new observation. Samples older than "
            "30 seconds at page load are marked stale. The sample time is not the last event time.</p>"
            "<p>Camera numbers are runtime positions. A name appears only when the running camera "
            "order matches saved settings and inventory identifies it unambiguously.</p>"
            "<p>Frame samples reset with the decoder; process counters can reset on restart. Skipped attempts can count as completed. API detection errors include local frame rejections. A successful "
            "inference can return no objects. Local event entries do not prove controller acknowledgement, "
            "delivery, or recording.</p></div>")
