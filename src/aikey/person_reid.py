"""Basic/legacy person ReID contract helpers (Protect 7.4.x).

Validates configuration for the local person ReID + segmentation service and
validates JSON responses from ``/v1/reid`` and ``/v1/segment`` without
requiring OpenVINO, NumPy, Pillow, or aiohttp at import time.
"""

from __future__ import annotations

import ipaddress
import math
from typing import Any
from urllib.parse import urlsplit

from .protocol import ContractError, _json_object

SEGMENT_TARGET = ":7445/segment-video"
DIMENSIONS = 1024
MAX_PERSONS = 8
MAX_RAW_SEGMENTS = 16
MAX_CONTOUR_POINTS = 256
_EPS = 1e-3


class PersonReIDError(ValueError):
    """A person ReID configuration, request, or response outside the accepted shape."""


def _finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def validate_config(value: Any) -> dict | None:
    """Validate ``person_reid: {"server": "http://<local-ip>:<port>"}`` or None."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"server"}:
        raise PersonReIDError("person_reid must be an object containing only server")
    server = value["server"]
    if not isinstance(server, str) or not server or not server.strip():
        raise PersonReIDError("person_reid.server must be a local HTTP server")
    parsed = urlsplit(server)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
    except ValueError:
        address = None
    if (parsed.scheme != "http" or address is None
            or not (address.is_loopback or address.is_private)
            or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment or parsed.username or parsed.password):
        # Person crops never leave this host or its private container network.
        raise PersonReIDError("person_reid.server must be a local HTTP server")
    return {"server": server.rstrip("/")}


def _normalize_vector(vector: list[Any], expected_dim: int = DIMENSIONS) -> list[float]:
    if not isinstance(vector, list) or len(vector) != expected_dim:
        raise PersonReIDError("Person ReID embedding has the wrong dimensions")
    if not all(_finite_number(v) for v in vector):
        raise PersonReIDError("Person ReID embedding has non-finite or nonnumeric values")
    scale = max(abs(v) for v in vector)
    if not scale:
        raise PersonReIDError("Person ReID embedding has zero norm")
    # Scale before squaring to prevent overflow/underflow at extreme magnitudes.
    scaled = [float(v) / float(scale) for v in vector]
    norm = math.hypot(*scaled)
    if not math.isfinite(norm) or norm == 0.0:
        raise PersonReIDError("Person ReID embedding has invalid norm")
    normalized = [round(v / norm, 6) for v in scaled]
    final_norm = math.hypot(*normalized)
    if not all(math.isfinite(v) for v in normalized) or not (0.99 <= final_norm <= 1.01):
        raise PersonReIDError("Person ReID embedding failed normalization")
    return normalized


def parse_embedding_response(
    raw: bytes,
    *,
    expected_model: str | None = None,
) -> tuple[str, list[float]]:
    """Validate a ``POST /v1/reid`` JSON reply and return ``(model, vector)``."""
    try:
        body = _json_object(raw)
    except ContractError as exc:
        raise PersonReIDError("Invalid person ReID response") from exc
    if set(body) != {"embedding", "model", "dim"}:
        raise PersonReIDError("Invalid person ReID response fields")
    model = body["model"]
    if (not isinstance(model, str) or not model.strip() or len(model) > 128
            or not model.isprintable()):
        raise PersonReIDError("Invalid person ReID model name")
    if expected_model is not None and model != expected_model:
        raise PersonReIDError("Person ReID model changed")
    if type(body["dim"]) is not int or body["dim"] != DIMENSIONS:
        raise PersonReIDError("Incompatible person ReID dimensions")
    return model, _normalize_vector(body["embedding"], DIMENSIONS)


def embedding_response(raw: bytes, *, expected_model: str | None = None) -> list[float]:
    """Validate and L2-normalize a ``POST /v1/reid`` JSON reply."""
    _, vector = parse_embedding_response(raw, expected_model=expected_model)
    return vector


def _validate_contour(contour: Any) -> list[list[float]]:
    if (not isinstance(contour, list)
            or not 3 <= len(contour) <= MAX_CONTOUR_POINTS):
        raise PersonReIDError("Invalid segment contour")
    cleaned: list[list[float]] = []
    for point in contour:
        if (not isinstance(point, list) or len(point) != 2
                or not _finite_number(point[0]) or not _finite_number(point[1])):
            raise PersonReIDError("Invalid segment contour point")
        px, py = float(point[0]), float(point[1])
        if not (0.0 <= px <= 1000.0 and 0.0 <= py <= 1000.0):
            raise PersonReIDError("Segment contour point out of range")
        cleaned.append([px, py])
    return cleaned


def _validate_bbox(bbox: Any) -> list[float]:
    if (not isinstance(bbox, list) or len(bbox) != 4
            or not all(_finite_number(v) for v in bbox)):
        raise PersonReIDError("Invalid segment bbox")
    x, y, w, h = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    if (x < 0.0 or y < 0.0 or w <= 0.0 or h <= 0.0
            or x > 1000.0 or y > 1000.0
            or x + w > 1000.0 + _EPS or y + h > 1000.0 + _EPS):
        raise PersonReIDError("Segment bbox out of range")
    return [x, y, min(w, 1000.0 - x), min(h, 1000.0 - y)]


def segment_response(raw: bytes) -> list[dict]:
    """Validate a ``POST /v1/segment`` JSON reply and return top person segments."""
    try:
        body = _json_object(raw)
    except ContractError as exc:
        raise PersonReIDError("Invalid segment response") from exc
    if "results" not in body or set(body) - {"results", "model"}:
        raise PersonReIDError("Invalid segment response fields")
    if "model" in body:
        model = body["model"]
        if (not isinstance(model, str) or not model.strip() or len(model) > 128
                or not model.isprintable()):
            raise PersonReIDError("Invalid segment model name")
    results = body["results"]
    if not isinstance(results, list) or len(results) > MAX_RAW_SEGMENTS:
        raise PersonReIDError("Invalid segment results list")
    cleaned: list[dict] = []
    allowed_keys = {"bbox", "contour", "contours", "objectType", "score"}
    for item in results:
        if not isinstance(item, dict) or not {"bbox", "contour", "objectType"} <= set(item):
            raise PersonReIDError("Invalid segment item")
        if set(item) - allowed_keys:
            raise PersonReIDError("Unexpected segment item field")
        if item["objectType"] != "person":
            raise PersonReIDError("Segment objectType must be person")
        bbox = _validate_bbox(item["bbox"])
        contour = _validate_contour(item["contour"])
        if "contours" in item:
            contours = item["contours"]
            if not isinstance(contours, list) or len(contours) > 8:
                raise PersonReIDError("Invalid segment contours")
            for sub in contours:
                _validate_contour(sub)
        score = item.get("score", 0.0)
        if not _finite_number(score) or not 0.0 <= float(score) <= 1.0:
            raise PersonReIDError("Invalid segment score")
        cleaned.append({
            "bbox": bbox,
            "contour": contour,
            "objectType": "person",
            "score": float(score),
        })
    cleaned.sort(key=lambda entry: entry["score"], reverse=True)
    return cleaned[:MAX_PERSONS]
