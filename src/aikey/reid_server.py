"""Local OpenVINO server for basic-mode person ReID and segmentation.

Runs outside the AI Key container on a host with OpenVINO installed:

- ``POST /v1/reid``: JPEG person crop -> 1024-d L2-normalized embedding
  (zero-padded from ``person-reidentification-retail-0288``'s 256 values or,
  with ``--reid-encoder clip-reid``, ``clip-reid-vit-b16-market1501``'s 512 values).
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
import math
from pathlib import Path
from typing import Any, Callable

REID_MODEL = "person-reidentification-retail-0288"
CLIP_REID_MODEL = "clip-reid-vit-b16-market1501"
CLIP_REID_FILE = "person_vit_clip_reid.onnx"
CLIP_REID_INPUT_H = 256
CLIP_REID_INPUT_W = 128
SEGMENT_MODEL = "instance-segmentation-person-0007"
REID_DIMENSIONS = 1024
REID_NATIVE_DIMENSIONS = {"retail-0288": 256, "clip-reid": 512}
SEGMENT_INPUT_W = 544
SEGMENT_INPUT_H = 320
SEGMENT_THRESHOLD = 0.5
MAX_PERSONS = 8
MAX_CONTOUR_POINTS = 128
_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAX_IMAGE_SIDE = 8192
_MAX_IMAGE_PIXELS = 40_000_000
_LETTERBOX_FILL = 114
_PERSON_CLASS = 0
_IMAGENET_MEAN = (0.485, 0.456, 0.406)
_IMAGENET_STD = (0.229, 0.224, 0.225)


class InputError(ValueError):
    """A request body or image outside the server's accepted bounds."""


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
    coords = (float(x1), float(y1), float(x2), float(y2))
    if not all(math.isfinite(v) for v in coords):
        return None
    x1, y1, x2, y2 = coords
    scale, _, _, pad_x, pad_y = letterbox_geometry(orig_w, orig_h, target_w, target_h)
    px1 = _clamp((x1 - pad_x) / scale, 0.0, float(orig_w))
    py1 = _clamp((y1 - pad_y) / scale, 0.0, float(orig_h))
    px2 = _clamp((x2 - pad_x) / scale, 0.0, float(orig_w))
    py2 = _clamp((y2 - pad_y) / scale, 0.0, float(orig_h))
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
    contours, _ = cv2.findContours(valid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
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
            int(round(_clamp(float(p[0][0]) * 1000.0 / new_w, 0.0, 1000.0))),
            int(round(_clamp(float(p[0][1]) * 1000.0 / new_h, 0.0, 1000.0))),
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
    pending: list[tuple[float, list[int], Any, tuple[float, float, float, float]]] = []
    count = min(len(boxes), len(labels), len(masks))
    for i in range(count):
        raw_label = labels[i]
        if hasattr(raw_label, "item") and not isinstance(raw_label, (int, float, bool)):
            raw_label = raw_label.item()
        if type(raw_label) is bool or not _finite_number(raw_label):
            continue
        if int(raw_label) != _PERSON_CLASS:
            continue
        box = boxes[i]
        if len(box) < 5:
            continue
        try:
            x1, y1, x2, y2, score = (
                float(box[0]), float(box[1]), float(box[2]), float(box[3]), float(box[4])
            )
        except (ValueError, TypeError, OverflowError):
            continue
        if (not all(math.isfinite(v) for v in (x1, y1, x2, y2, score))
                or not (threshold <= score <= 1.0)):
            continue
        bbox = unletterbox_box(x1, y1, x2, y2, orig_w, orig_h, target_w, target_h)
        if bbox is None:
            continue
        pending.append((score, bbox, masks[i], (x1, y1, x2, y2)))
    pending.sort(key=lambda item: item[0], reverse=True)
    candidates: list[dict] = []
    for score, bbox, mask, box_in_plane in pending[:max_persons]:
        raw_contour = None
        try:
            raw_contour = contour_fn(
                mask, box_in_plane, orig_w, orig_h,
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
    return candidates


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
    """Resize RGB image to (W,H) bilinear, scale to 0..1, normalize with ImageNet mean/std, float32 NCHW."""
    import numpy as np
    from PIL import Image

    pixels = np.asarray(picture.resize((width, height), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    mean = np.asarray(_IMAGENET_MEAN, dtype=np.float32)
    std = np.asarray(_IMAGENET_STD, dtype=np.float32)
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


def _open_jpeg(jpeg: bytes):
    """Validate JPEG header/dimensions before full decode and return an RGB Image."""
    from PIL import Image

    try:
        with Image.open(BytesIO(jpeg)) as picture:
            if (picture.format != "JPEG"
                    or picture.width <= 0 or picture.height <= 0
                    or max(picture.size) > _MAX_IMAGE_SIDE
                    or picture.width * picture.height > _MAX_IMAGE_PIXELS):
                raise InputError("JPEG image required")
            picture.load()
            return picture.convert("RGB")
    except InputError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InputError("Unreadable JPEG") from exc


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
            raise ValueError(f"Unsupported ReID encoder: {reid_encoder!r}")
        import openvino as ov

        root = Path(models_dir)
        seg_xml = root / f"{SEGMENT_MODEL}.xml"
        if reid_encoder == "retail-0288":
            reid_path = root / f"{REID_MODEL}.xml"
            if not reid_path.is_file() or not seg_xml.is_file():
                raise FileNotFoundError(
                    f"Expected {REID_MODEL}.xml and {SEGMENT_MODEL}.xml in {root}"
                )
        else:
            reid_path = root / "clip_reid" / CLIP_REID_FILE
            if not reid_path.is_file():
                raise FileNotFoundError(
                    f"Expected CLIP-ReID model {CLIP_REID_FILE} at {reid_path}"
                )
            if not seg_xml.is_file():
                raise FileNotFoundError(
                    f"Expected {SEGMENT_MODEL}.xml in {root}"
                )
        core = ov.Core()
        if cache_dir:
            Path(cache_dir).mkdir(parents=True, exist_ok=True)
            core.set_property({"CACHE_DIR": str(cache_dir)})
        self.device = device
        self.reid_encoder = reid_encoder
        if reid_encoder == "retail-0288":
            self.reid_model = REID_MODEL
            self.reid = core.compile_model(str(reid_path), device)
            self.reid_input = self.reid.input(0)
            shape = list(self.reid_input.shape)
            self.reid_h = int(shape[2]) if len(shape) == 4 and shape[2] > 0 else 256
            self.reid_w = int(shape[3]) if len(shape) == 4 and shape[3] > 0 else 128
        else:
            reid_ir = core.read_model(str(reid_path))
            reid_ir.reshape({reid_ir.input(0): [1, 3, CLIP_REID_INPUT_H, CLIP_REID_INPUT_W]})
            self.reid_model = CLIP_REID_MODEL
            self.reid_h = CLIP_REID_INPUT_H
            self.reid_w = CLIP_REID_INPUT_W
            self.reid = core.compile_model(reid_ir, device)
            self.reid_input = self.reid.input(0)

        reid_outputs = list(self.reid.outputs)
        if len(reid_outputs) != 1:
            raise ValueError(f"Expected single ReID output, got {len(reid_outputs)}")
        expected_dim = REID_NATIVE_DIMENSIONS[reid_encoder]
        self.reid_native_dim = expected_dim
        out_shape = getattr(reid_outputs[0], "partial_shape", None)
        if out_shape is not None and getattr(out_shape, "is_static", False):
            total = 1
            for dim_val in list(out_shape):
                total *= int(dim_val.get_length() if hasattr(dim_val, "get_length") else dim_val)
            if total != expected_dim:
                raise ValueError(
                    f"ReID encoder {reid_encoder} expected {expected_dim} outputs, got {total}"
                )

        self.segmenter = core.compile_model(str(seg_xml), device)
        self.segmenter_input = self.segmenter.input(0)
        seg_shape = list(self.segmenter_input.shape)
        self.seg_h = int(seg_shape[2]) if len(seg_shape) == 4 and seg_shape[2] > 0 else SEGMENT_INPUT_H
        self.seg_w = int(seg_shape[3]) if len(seg_shape) == 4 and seg_shape[3] > 0 else SEGMENT_INPUT_W

    def reidentify(self, jpeg: bytes) -> list[float]:
        rgb = _open_jpeg(jpeg)
        encoder = getattr(self, "reid_encoder", "retail-0288")
        if encoder == "clip-reid":
            pixels = clip_reid_pixels(rgb, width=self.reid_w, height=self.reid_h)
        else:
            pixels = reid_pixels(rgb, width=self.reid_w, height=self.reid_h)
        outputs = self.reid({self.reid_input: pixels})
        if len(outputs) != 1:
            raise ValueError("ReID model returned multiple outputs")
        raw_vector = next(iter(outputs.values())).reshape(-1)
        expected_dim = getattr(self, "reid_native_dim", REID_NATIVE_DIMENSIONS.get(encoder))
        if expected_dim is None or len(raw_vector) != expected_dim:
            raise ValueError(
                f"ReID output dimension mismatch: expected {expected_dim}, got {len(raw_vector)}"
            )
        return pad_embedding(raw_vector, dim=REID_DIMENSIONS)

    def segment(self, jpeg: bytes) -> list[dict]:
        rgb = _open_jpeg(jpeg)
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
    """Read a bounded JPEG upload from multipart field ``image``."""
    from aiohttp import BodyPartReader

    from .multipart_input import read_part

    if request.content_type != "multipart/form-data":
        raise InputError("multipart/form-data required")
    reader = await request.multipart()
    data = None
    while (part := await reader.next()) is not None:
        if not isinstance(part, BodyPartReader) or part.name != "image" or data is not None:
            raise InputError("Unexpected or repeated part")
        data = await read_part(part, _MAX_IMAGE_BYTES)
    if not data or len(data) < 3 or data[:3] != b"\xff\xd8\xff":
        raise InputError("JPEG image required")
    return data


_MAX_PENDING_REQUESTS = 8


def build_app(models: Any, *, max_pending: int = _MAX_PENDING_REQUESTS):
    from aiohttp import web
    from aiohttp.http_exceptions import BadHttpMessage

    if type(max_pending) is not int or max_pending < 1:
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
    operations = set()

    def unavailable() -> web.Response:
        return web.json_response({"error": "model_unavailable"}, status=503)

    async def run_owned(request, function, args, fail_counter):
        # The owning task, not its HTTP waiter, holds the OpenVINO lock until
        # the non-cancellable worker thread finishes. Repeated waiter
        # cancellation cannot release the lock early or overlap inference calls.
        async with lock:
            if request.transport is None or request.transport.is_closing():
                return None, web.Response(status=499)
            try:
                return await asyncio.to_thread(function, *args), None
            except InputError:
                counters["rejected"] += 1
                return None, web.json_response({"error": "invalid_input"}, status=400)
            except Exception:
                counters[fail_counter] += 1
                return None, web.json_response({"error": "inference_failed"}, status=500)

    def completed(work):
        operations.discard(work)
        if not work.cancelled():
            work.exception()  # Observe completion even after the client left.

    async def run(request, function, args, fail_counter):
        if len(operations) >= max_pending:
            return None, web.json_response({"error": "server_busy"}, status=503)
        work = asyncio.create_task(run_owned(request, function, args, fail_counter))
        operations.add(work)
        work.add_done_callback(completed)
        return await asyncio.shield(work)

    async def drain(_app):
        if operations:
            await asyncio.shield(asyncio.gather(*tuple(operations), return_exceptions=True))

    async def reid(request: web.Request) -> web.Response:
        counters["reid_requests"] += 1
        if getattr(models, "reid", None) is None:
            return unavailable()
        try:
            jpeg = await read_image(request)
        except (ValueError, AssertionError, BadHttpMessage, RuntimeError):
            counters["rejected"] += 1
            return web.json_response({"error": "invalid_request"}, status=400)
        vector, error = await run(request, models.reidentify, (jpeg,), "reid_failed")
        if error is not None:
            return error
        counters["reid_succeeded"] += 1
        return web.json_response({
            "embedding": vector,
            "dim": len(vector),
            "model": getattr(models, "reid_model", REID_MODEL),
        })

    async def segment(request: web.Request) -> web.Response:
        counters["segment_requests"] += 1
        if getattr(models, "segmenter", None) is None:
            return unavailable()
        try:
            jpeg = await read_image(request)
        except (ValueError, AssertionError, BadHttpMessage, RuntimeError):
            counters["rejected"] += 1
            return web.json_response({"error": "invalid_request"}, status=400)
        results, error = await run(request, models.segment, (jpeg,), "segment_failed")
        if error is not None:
            return error
        counters["segment_succeeded"] += 1
        return web.json_response({"results": results, "model": SEGMENT_MODEL})

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({
            "status": "ok",
            "models": {
                "reid": (
                    getattr(models, "reid_model", REID_MODEL)
                    if getattr(models, "reid", None) is not None
                    else None
                ),
                "segmenter": SEGMENT_MODEL if getattr(models, "segmenter", None) is not None else None,
            },
            **counters,
        })

    app = web.Application(client_max_size=_MAX_IMAGE_BYTES + 131072)
    app.router.add_post("/v1/reid", reid)
    app.router.add_post("/v1/segment", segment)
    app.router.add_get("/healthz", health)
    app.on_cleanup.append(drain)
    return app


def main(argv: list[str] | None = None) -> int:
    from aiohttp import web

    parser = argparse.ArgumentParser(prog="local-reid-server")
    parser.add_argument(
        "--models",
        required=True,
        help=(
            f"directory with {SEGMENT_MODEL}.xml and either {REID_MODEL}.xml "
            f"(retail-0288) or clip_reid/{CLIP_REID_FILE} (clip-reid)"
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
    args = parser.parse_args(argv)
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
