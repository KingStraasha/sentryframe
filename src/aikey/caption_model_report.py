"""Public projection of a model identifier, never arbitrary provider output."""
import re

# Permit model names, namespace/name and Ollama tags, not URLs or file paths.
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)?(?::[A-Za-z0-9][A-Za-z0-9._-]*)?")


def model_id(value, headers=None):
    if not isinstance(value, str) or not 1 <= len(value) <= 200 or not _MODEL.fullmatch(value):
        return None
    for name, credential in (headers or {}).items():
        if name in {"Authorization", "x-api-key"}:
            key = credential.removeprefix("Bearer ") if name == "Authorization" else credential
            if key and key in value:
                return None
    return value


def project(report):
    if not isinstance(report, dict):
        return None  # Older worker or no trustworthy observation.
    state = report.get("observation")
    if state == "reported":
        model = model_id(report.get("model"))
        return {"observation": "reported" if model else "unavailable", "model": model}
    if state in ("not_observed", "unavailable"):
        return {"observation": state, "model": None}
    return None
