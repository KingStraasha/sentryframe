"""Local OpenVINO server for basic-mode person ReID and segmentation.

Runs outside the AI Key container on a host with OpenVINO installed:

- ``POST /v1/reid``: JPEG person crop -> 1024-d L2-normalized embedding
  (zero-padded from ``person-reidentification-retail-0288``'s 256 values).
- ``POST /v1/segment``: JPEG video frame -> up to 8 person boxes and contours
  in 0..1000 per-mille coordinates of the original frame using
  ``instance-segmentation-person-0007``.
- ``GET /healthz``: model readiness and aggregate counters only (no media).

Heavy dependencies (OpenVINO, NumPy, Pillow, OpenCV, aiohttp) are imported
lazily so pure helper functions can be imported and unit-tested anywhere.
"""

from __future__ import annotations

import argparse
import asyncio
from io import BytesIO
import ipaddress
import math
from pathlib import Path
from typing import Any, Callable

REID_MODEL = "person-reidentification-retail-0288"
CLIP_REID_MODEL = "clip-reid-vit-b16-market1501"
CLIP_REID_FILE = "person_vit_clip_reid.onnx"
CLIP_REID_INPUT_H = 256
CLIP_REID_INPUT_W = 128
_IMAGENET_MEAN = (0.485, 0.456, 0.406)
_IMAGENET_STD = (0.229, 0.224, 0.225)
SEGMENT_MODEL = "instance-segmentation-person-0007"
REID_DIMENSIONS = 1024
SEGMENT_INPUT_W = 544
SEGMENT_INPUT_H = 320
SEGMENT_THRESHOLD = 0.5
MAX_PERSONS = 8
MAX_CONTOUR_POINTS = 128
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_REQUEST_BYTES = _MAX_IMAGE_BYTES + 131072
_MAX_IMAGE_SIDE = 8192
_MAX_IMAGE_PIXELS = 40_000_000
_DEFAULT_MAX_PENDING = 8
_LETTERBOX_FILL = 114
_PERSON_CLASS = 0
_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(value)
    for value in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "fc00::/7",
    )
)


class InputError(ValueError):
    """A request body or image outside the server's accepted bounds."""


def _bind_host_allowed(host: str, allow_private: bool = False) -> bool:
    """Return True when ``host`` is a permitted bind address for this server.

    Allows ``localhost`` and loopback IP literals by default. Literal RFC1918,
    CGNAT (``100.64.0.0/10``), and IPv6 ULA (``fc00::/7``) addresses require
    ``allow_private=True``. Wildcard addresses (``0.0.0.0``, ``::``) and
    non-private hosts are always rejected.
    """
    if not isinstance(host, str):
        return False
    candidate = host.strip()
    if not candidate:
        return False
    if candidate.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return False
    if address.is_unspecified:
        return False
    if address.is_loopback:
        return True
    return allow_private and any(address in network for network in _PRIVATE_NETWORKS)


def _open_jpeg(jpeg: bytes):
    """Validate JPEG header and dimensions before decoding pixels into RGB."""
    from PIL import Image

    if (
        not isinstance(jpeg, (bytes, bytearray, memoryview))
        or len(jpeg) < 3
        or bytes(jpeg[:3]) != b"\xff\xd8\xff"
    ):
        raise InputError("JPEG image required")
    try:
        picture = Image.open(BytesIO(jpeg))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InputError("Unreadable JPEG image") from exc
    try:
        if picture.format != "JPEG":
            raise InputError("JPEG image required")
        width, height = picture.size
        if (
            width <= 0
            or height <= 0
            or max(width, height) > _MAX_IMAGE_SIDE
            or width * height > _MAX_IMAGE_PIXELS
        ):
            raise InputError("JPEG dimensions out of bounds")
        return picture.convert("RGB")
    except InputError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InputError("Unreadable JPEG image") from exc
    finally:
        picture.close()


def _finite_number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def pad_embedding(vector: Any, dim: int = REID_DIMENSIONS) -> list[float]:
    """L2-normalize a 1..dim vector and zero-pad to ``dim`` values.

    Zero padding leaves cosine similarity unchanged while matching Protect's
    legacy ``ramDetections.reidEmbedding vector(1024)`` schema.
    """
    if hasattr(vector, "tolist"):
        vector = vector.tolist()
    if not isinstance(vector, list) or not 1 <= len(vector) <= dim:
        raise ValueError("Embedding vector has the wrong size")
    converted: list[float] = []
    for item in vector:
        if type(item) is bool:
            raise ValueError("Embedding vector contains boolean value")
        if hasattr(item, "item") and not isinstance(item, (int, float)):
            item = item.item()
        if not _finite_number(item):
            raise ValueError("Embedding vector contains non-finite or nonnumeric value")
        converted.append(float(item))
    scale = max(abs(v) for v in converted)
    if not scale:
        raise ValueError("Embedding vector has zero norm")
    scaled = [v / scale for v in converted]
    norm = math.hypot(*scaled)
    if not math.isfinite(norm) or norm == 0.0:
        raise ValueError("Embedding vector has invalid norm")
    normalized = [round(v / norm, 6) for v in scaled]
    if len(normalized) < dim:
        normalized.extend([0.0] * (dim - len(normalized)))
    return normalized


def letterbox_geometry(
    orig_w: int,
    orig_h: int,
    target_w: int = SEGMENT_INPUT_W,
    target_h: int = SEGMENT_INPUT_H,
) -> tuple[float, int, int, int, int]:
    """Compute aspect-preserving letterbox scale, resized dims, and padding."""
    if orig_w <= 0 or orig_h <= 0 or target_w <= 0 or target_h <= 0:
        raise ValueError("Image dimensions must be positive")
    scale = min(target_w / orig_w, target_h / orig_h)
    new_w = max(1, min(target_w, round(orig_w * scale)))
    new_h = max(1, min(target_h, round(orig_h * scale)))
    pad_x = (target_w - new_w) // 2
    pad_y = (target_h - new_h) // 2
    return scale, new_w, new_h, pad_x, pad_y


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def unletterbox_box(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    orig_w: int,
    orig_h: int,
    target_w: int = SEGMENT_INPUT_W,
    target_h: int = SEGMENT_INPUT_H,
) -> list[int] | None:
    """Map a box from the letterboxed input plane to original 0..1000 per-mille [x,y,w,h]."""
    scale, _, _, pad_x, pad_y = letterbox_geometry(orig_w, orig_h, target_w, target_h)
    px1 = _clamp((float(x1) - pad_x) / scale, 0.0, float(orig_w))
    py1 = _clamp((float(y1) - pad_y) / scale, 0.0, float(orig_h))
    px2 = _clamp((float(x2) - pad_x) / scale, 0.0, float(orig_w))
    py2 = _clamp((float(y2) - pad_y) / scale, 0.0, float(orig_h))
    if px2 <= px1 or py2 <= py1:
        return None
    mx1 = int(round(_clamp(px1 * 1000.0 / orig_w, 0.0, 1000.0)))
    my1 = int(round(_clamp(py1 * 1000.0 / orig_h, 0.0, 1000.0)))
    mx2 = int(round(_clamp(px2 * 1000.0 / orig_w, 0.0, 1000.0)))
    my2 = int(round(_clamp(py2 * 1000.0 / orig_h, 0.0, 1000.0)))
    mw = max(1, min(1000 - mx1, mx2 - mx1)) if mx1 < 1000 else 0
    mh = max(1, min(1000 - my1, my2 - my1)) if my1 < 1000 else 0
    if mw <= 0 or mh <= 0:
        return None
    return [mx1, my1, mw, mh]


def rect_contour(bbox: list[int | float]) -> list[list[int]]:
    """Fallback 4-corner contour matching a 0..1000 per-mille [x,y,w,h] bbox."""
    x, y, w, h = bbox
    x1 = int(round(_clamp(float(x), 0.0, 1000.0)))
    y1 = int(round(_clamp(float(y), 0.0, 1000.0)))
    x2 = int(round(_clamp(float(x + w), 0.0, 1000.0)))
    y2 = int(round(_clamp(float(y + h), 0.0, 1000.0)))
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def _sanitize_contour(points: Any, max_points: int = MAX_CONTOUR_POINTS) -> list[list[int]] | None:
    if not isinstance(points, list) or len(points) < 3:
        return None
    if len(points) > max_points:
        step = len(points) / max_points
        points = [points[int(i * step)] for i in range(max_points)]
    cleaned: list[list[int]] = []
    for pt in points:
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            return None
        if not (_finite_number(float(pt[0])) and _finite_number(float(pt[1]))):
            return None
        cx = int(round(_clamp(float(pt[0]), 0.0, 1000.0)))
        cy = int(round(_clamp(float(pt[1]), 0.0, 1000.0)))
        cleaned.append([cx, cy])
    return cleaned if len(cleaned) >= 3 else None


def extract_contour_points(
    mask_2d: Any,
    box_in_plane: tuple[float, float, float, float],
    orig_w: int,
    orig_h: int,
    *,
    target_w: int = SEGMENT_INPUT_W,
    target_h: int = SEGMENT_INPUT_H,
    max_points: int = MAX_CONTOUR_POINTS,
) -> list[list[int]] | None:
    """Extract the largest external contour of a detection mask in 0..1000 per-mille coords.

    Returns ``None`` if OpenCV is unavailable or extraction produces fewer than 3 points.
    """
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None

    scale, new_w, new_h, pad_x, pad_y = letterbox_geometry(orig_w, orig_h, target_w, target_h)
    bx1 = int(max(0, min(target_w - 1, math.floor(box_in_plane[0]))))
    by1 = int(max(0, min(target_h - 1, math.floor(box_in_plane[1]))))
    bx2 = int(max(bx1 + 1, min(target_w, math.ceil(box_in_plane[2]))))
    by2 = int(max(by1 + 1, min(target_h, math.ceil(box_in_plane[3]))))
    bw, bh = bx2 - bx1, by2 - by1
    if bw <= 0 or bh <= 0:
        return None

    raw_mask = np.asarray(mask_2d, dtype=np.float32)
    resized = cv2.resize(raw_mask, (bw, bh), interpolation=cv2.INTER_LINEAR)
    binary_box = (resized >= SEGMENT_THRESHOLD).astype(np.uint8) * 255
    canvas = np.zeros((target_h, target_w), dtype=np.uint8)
    canvas[by1:by2, bx1:bx2] = binary_box

    valid = canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w]
    if valid.size == 0 or not np.any(valid):
        return None
    full_mask = cv2.resize(valid, (orig_w, orig_h), interpolation=cv2.INTER_NEAREST)
    contours, _ = cv2.findContours(full_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    perimeter = cv2.arcLength(largest, True)
    epsilon = max(1.0, 0.005 * perimeter)
    approx = cv2.approxPolyDP(largest, epsilon, True)
    while len(approx) > max_points:
        epsilon *= 1.5
        approx = cv2.approxPolyDP(largest, epsilon, True)
    if len(approx) < 3:
        return None
    pts = [
        [
            int(round(_clamp(float(p[0][0]) * 1000.0 / orig_w, 0.0, 1000.0))),
            int(round(_clamp(float(p[0][1]) * 1000.0 / orig_h, 0.0, 1000.0))),
        ]
        for p in approx
    ]
    return _sanitize_contour(pts, max_points=max_points)


def decode_segments(
    boxes: Any,
    labels: Any,
    masks: Any,
    orig_w: int,
    orig_h: int,
    *,
    threshold: float = SEGMENT_THRESHOLD,
    max_persons: int = MAX_PERSONS,
    contour_fn: Callable[..., list[list[int]] | None] | None = None,
    target_w: int = SEGMENT_INPUT_W,
    target_h: int = SEGMENT_INPUT_H,
) -> list[dict]:
    """Decode model outputs ``(boxes, labels, masks)`` into 0..1000 per-mille person segments."""
    if contour_fn is None:
        contour_fn = extract_contour_points
    candidates: list[dict] = []
    count = min(len(boxes), len(labels), len(masks))
    for i in range(count):
        label = int(labels[i])
        if label != _PERSON_CLASS:
            continue
        box = boxes[i]
        if len(box) < 5:
            continue
        x1, y1, x2, y2, score = (float(box[0]), float(box[1]), float(box[2]), float(box[3]), float(box[4]))
        if not (math.isfinite(score) and threshold <= score <= 1.0):
            continue
        bbox = unletterbox_box(x1, y1, x2, y2, orig_w, orig_h, target_w, target_h)
        if bbox is None:
            continue
        raw_contour = None
        try:
            raw_contour = contour_fn(
                masks[i], (x1, y1, x2, y2), orig_w, orig_h,
                target_w=target_w, target_h=target_h,
            )
        except Exception:
            raw_contour = None
        contour = _sanitize_contour(raw_contour) if raw_contour is not None else None
        if contour is None:
            contour = rect_contour(bbox)
        candidates.append({
            "bbox": bbox,
            "contour": contour,
            "objectType": "person",
            "score": round(score, 6),
        })
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates[:max_persons]


def reid_pixels(picture: Any, width: int = 128, height: int = 256):
    """Resize RGB image to (W,H) bilinear, convert RGB->BGR, float32 0..255 NCHW."""
    import numpy as np
    from PIL import Image

    pixels = np.asarray(picture.resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32)
    return pixels[:, :, ::-1].transpose(2, 0, 1)[None].copy()


def clip_reid_pixels(
    picture: Any,
    width: int = CLIP_REID_INPUT_W,
    height: int = CLIP_REID_INPUT_H,
):
    """Resize RGB image to (W,H) bilinear, scale 0..1, ImageNet-normalize, float32 NCHW."""
    import numpy as np
    from PIL import Image

    pixels = (
        np.asarray(picture.resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32)
        / 255.0
    )
    mean = np.array(_IMAGENET_MEAN, dtype=np.float32)
    std = np.array(_IMAGENET_STD, dtype=np.float32)
    normalized = (pixels - mean) / std
    return np.ascontiguousarray(normalized.transpose(2, 0, 1)[None], dtype=np.float32)


def letterbox_pixels(
    picture: Any,
    target_w: int = SEGMENT_INPUT_W,
    target_h: int = SEGMENT_INPUT_H,
):
    """Aspect-preserving letterbox to BGR float32 0..255 NCHW canvas filled with 114."""
    import numpy as np
    from PIL import Image

    orig_w, orig_h = picture.size
    _, new_w, new_h, pad_x, pad_y = letterbox_geometry(orig_w, orig_h, target_w, target_h)
    resized = np.asarray(picture.resize((new_w, new_h), Image.Resampling.BILINEAR), dtype=np.float32)
    bgr = resized[:, :, ::-1]
    canvas = np.full((target_h, target_w, 3), _LETTERBOX_FILL, dtype=np.float32)
    canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = bgr
    return canvas.transpose(2, 0, 1)[None].copy()


class Models:
    """Compiled OpenVINO models for person ReID and instance segmentation."""

    def __init__(
        self,
        models_dir: str | Path,
        *,
        device: str = "CPU",
        cache_dir: str | None = None,
        reid_encoder: str = "retail-0288",
    ) -> None:
        if reid_encoder not in ("retail-0288", "clip-reid"):
            raise ValueError(
                f"Unsupported reid_encoder {reid_encoder!r}; expected 'retail-0288' or 'clip-reid'"
            )
        import openvino as ov

        root = Path(models_dir)
        seg_xml = root / f"{SEGMENT_MODEL}.xml"
        if reid_encoder == "clip-reid":
            reid_path = root / "clip_reid" / CLIP_REID_FILE
            if not reid_path.is_file() or not seg_xml.is_file():
                raise FileNotFoundError(
                    f"Expected clip_reid/{CLIP_REID_FILE} and {SEGMENT_MODEL}.xml in {root}"
                )
        else:
            reid_path = root / f"{REID_MODEL}.xml"
            if not reid_path.is_file() or not seg_xml.is_file():
                raise FileNotFoundError(
                    f"Expected {REID_MODEL}.xml and {SEGMENT_MODEL}.xml in {root}"
                )
        core = ov.Core()
        if cache_dir:
            Path(cache_dir).mkdir(parents=True, exist_ok=True)
            core.set_property({"CACHE_DIR": str(cache_dir)})
        self.device = device
        self.reid_encoder = reid_encoder
        if reid_encoder == "clip-reid":
            ir_model = core.read_model(str(reid_path))
            ir_model.reshape([1, 3, CLIP_REID_INPUT_H, CLIP_REID_INPUT_W])
            self.reid = core.compile_model(ir_model, device)
            self.reid_input = self.reid.input(0)
            self.reid_model = CLIP_REID_MODEL
            self.reid_h = CLIP_REID_INPUT_H
            self.reid_w = CLIP_REID_INPUT_W
        else:
            self.reid = core.compile_model(str(reid_path), device)
            self.reid_input = self.reid.input(0)
            shape = list(self.reid_input.shape)
            self.reid_model = REID_MODEL
            self.reid_h = int(shape[2]) if len(shape) == 4 and shape[2] > 0 else 256
            self.reid_w = int(shape[3]) if len(shape) == 4 and shape[3] > 0 else 128

        self.segmenter = core.compile_model(str(seg_xml), device)
        self.segmenter_input = self.segmenter.input(0)
        seg_shape = list(self.segmenter_input.shape)
        self.seg_h = int(seg_shape[2]) if len(seg_shape) == 4 and seg_shape[2] > 0 else SEGMENT_INPUT_H
        self.seg_w = int(seg_shape[3]) if len(seg_shape) == 4 and seg_shape[3] > 0 else SEGMENT_INPUT_W

    def reidentify(self, jpeg: bytes) -> list[float]:
        with _open_jpeg(jpeg) as rgb:
            if getattr(self, "reid_encoder", "retail-0288") == "clip-reid":
                pixels = clip_reid_pixels(rgb, width=self.reid_w, height=self.reid_h)
            else:
                pixels = reid_pixels(rgb, width=self.reid_w, height=self.reid_h)
        outputs = self.reid({self.reid_input: pixels})
        raw_vector = next(iter(outputs.values())).reshape(-1)
        return pad_embedding(raw_vector, dim=REID_DIMENSIONS)

    def segment(self, jpeg: bytes) -> list[dict]:
        with _open_jpeg(jpeg) as rgb:
            orig_w, orig_h = rgb.size
            pixels = letterbox_pixels(rgb, target_w=self.seg_w, target_h=self.seg_h)
        outputs = self.segmenter({self.segmenter_input: pixels})
        port_outputs = [outputs[port] for port in self.segmenter.outputs]
        if len(port_outputs) < 3:
            raise ValueError("Segmenter model returned fewer than 3 outputs")
        boxes, labels, masks = port_outputs[0], port_outputs[1], port_outputs[2]
        return decode_segments(
            boxes,
            labels,
            masks,
            orig_w,
            orig_h,
            target_w=self.seg_w,
            target_h=self.seg_h,
        )


async def read_image(request: Any) -> bytes:
    """Read one bounded JPEG upload from multipart field ``image``."""
    from aiohttp import BodyPartReader
    from .multipart_input import MultipartInputError, read_part

    content_length = getattr(request, "content_length", None)
    if content_length is not None and content_length > _MAX_REQUEST_BYTES:
        raise InputError("request exceeds maximum size")
    if (request.content_type or "").lower() != "multipart/form-data":
        raise InputError("multipart/form-data required")
    # aiohttp's client_max_size does not cover the streaming multipart reader.
    # Require a known, uncompressed size for the entire body, not just its image.
    if content_length is None:
        raise InputError("Content-Length required for image uploads")
    encoding = request.headers.get("Content-Encoding", "identity")
    if encoding.strip().lower() != "identity":
        raise InputError("compressed image uploads are not supported")
    reader = await request.multipart()
    data = None
    while True:
        part = await reader.next()
        if part is None:
            break
        if not isinstance(part, BodyPartReader):
            raise InputError("nested multipart part not allowed")
        if part.name != "image":
            raise InputError("unexpected multipart part")
        if data is not None:
            raise InputError("duplicate image part")
        try:
            data = await read_part(part, _MAX_IMAGE_BYTES)
        except MultipartInputError as exc:
            raise InputError(str(exc)) from exc
    if not data or len(data) < 3 or data[:3] != b"\xff\xd8\xff":
        raise InputError("JPEG image required")
    return data


def build_app(models: Any, *, max_pending: int = _DEFAULT_MAX_PENDING):
    from aiohttp import web
    from aiohttp.http_exceptions import BadHttpMessage

    if type(max_pending) is not int or max_pending <= 0:
        raise ValueError("max_pending must be a positive integer")

    counters = {
        "reid_requests": 0,
        "reid_succeeded": 0,
        "reid_failed": 0,
        "segment_requests": 0,
        "segment_succeeded": 0,
        "segment_failed": 0,
        "rejected": 0,
    }
    lock = asyncio.Lock()
    pending = 0
    operations: set[asyncio.Task[Any]] = set()

    def unavailable() -> web.Response:
        return web.json_response({"error": "model_unavailable"}, status=503)

    def busy() -> web.Response:
        return web.json_response({"error": "server_busy"}, status=503)

    def try_admit() -> bool:
        nonlocal pending
        if pending >= max_pending:
            return False
        pending += 1
        return True

    def release_slot() -> None:
        nonlocal pending
        pending -= 1

    def completed(work: asyncio.Task[Any]) -> None:
        operations.discard(work)
        release_slot()
        if not work.cancelled():
            work.exception()

    async def run_owned(
        request: web.Request,
        fn: Callable[[bytes], Any],
        jpeg: bytes,
        kind: str,
    ) -> tuple[Any, web.Response | None]:
        # Hold the inference lock for the full thread lifetime even if the HTTP
        # waiter is cancelled while waiting or executing.
        async with lock:
            if request.transport is None or request.transport.is_closing():
                return None, web.Response(status=499)
            try:
                return await asyncio.to_thread(fn, jpeg), None
            except InputError:
                counters["rejected"] += 1
                return None, web.json_response({"error": "invalid_input"}, status=400)
            except Exception:
                counters[f"{kind}_failed"] += 1
                return None, web.json_response({"error": "inference_failed"}, status=500)

    async def handle_image(
        request: web.Request,
        fn: Callable[[bytes], Any],
        kind: str,
    ) -> tuple[Any, web.Response | None]:
        if not try_admit():
            return None, busy()
        handed_off = False
        try:
            try:
                jpeg = await read_image(request)
            except (InputError, ValueError, AssertionError, BadHttpMessage, RuntimeError):
                counters["rejected"] += 1
                return None, web.json_response({"error": "invalid_request"}, status=400)
            work = asyncio.create_task(run_owned(request, fn, jpeg, kind))
            handed_off = True
            operations.add(work)
            work.add_done_callback(completed)
            return await asyncio.shield(work)
        finally:
            if not handed_off:
                release_slot()

    async def drain(_app: web.Application) -> None:
        if operations:
            await asyncio.shield(asyncio.gather(*tuple(operations), return_exceptions=True))

    async def reid(request: web.Request) -> web.Response:
        counters["reid_requests"] += 1
        if getattr(models, "reid", None) is None:
            return unavailable()
        vector, error = await handle_image(request, models.reidentify, "reid")
        if error is not None:
            return error
        counters["reid_succeeded"] += 1
        reid_model = getattr(models, "reid_model", REID_MODEL)
        return web.json_response({"embedding": vector, "dim": len(vector), "model": reid_model})

    async def segment(request: web.Request) -> web.Response:
        counters["segment_requests"] += 1
        if getattr(models, "segmenter", None) is None:
            return unavailable()
        results, error = await handle_image(request, models.segment, "segment")
        if error is not None:
            return error
        counters["segment_succeeded"] += 1
        return web.json_response({"results": results, "model": SEGMENT_MODEL})

    async def health(_request: web.Request) -> web.Response:
        reid_model = getattr(models, "reid_model", REID_MODEL)
        return web.json_response({
            "status": "ok",
            "models": {
                "reid": reid_model if getattr(models, "reid", None) is not None else None,
                "segmenter": SEGMENT_MODEL if getattr(models, "segmenter", None) is not None else None,
            },
            **counters,
        })

    app = web.Application(client_max_size=_MAX_REQUEST_BYTES)
    app.router.add_post("/v1/reid", reid)
    app.router.add_post("/v1/segment", segment)
    app.router.add_get("/healthz", health)
    app.on_cleanup.append(drain)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="local-reid-server")
    parser.add_argument(
        "--models",
        required=True,
        help=(
            f"directory with {REID_MODEL}.xml (or clip_reid/{CLIP_REID_FILE}) "
            f"and {SEGMENT_MODEL}.xml"
        ),
    )
    parser.add_argument(
        "--reid-encoder",
        choices=("retail-0288", "clip-reid"),
        default="retail-0288",
        help="person ReID encoder to load (default: retail-0288)",
    )
    parser.add_argument("--device", default="CPU", help="OpenVINO device (default: CPU)")
    parser.add_argument("--cache-dir", help="writable OpenVINO compile cache directory")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8182)
    parser.add_argument(
        "--allow-private-network",
        action="store_true",
        help="allow binding to a literal RFC1918, 100.64.0.0/10, or IPv6 ULA address",
    )
    args = parser.parse_args(argv)
    if not _bind_host_allowed(args.host, allow_private=args.allow_private_network):
        parser.error(
            f"refusing to bind non-loopback host {args.host!r}; "
            "use localhost/loopback or a literal private address with --allow-private-network "
            "(wildcard addresses 0.0.0.0 and :: are not allowed)"
        )
    from aiohttp import web

    models = Models(
        args.models,
        device=args.device,
        cache_dir=args.cache_dir,
        reid_encoder=args.reid_encoder,
    )
    web.run_app(build_app(models), host=args.host, port=args.port, access_log=None, print=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
