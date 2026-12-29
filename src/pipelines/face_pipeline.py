"""Bounded dlib extraction. Only models and their inference lock are shared."""

import math
import threading
from io import BytesIO

import numpy as np
import streamlit as st
from PIL import Image, ImageOps


@st.cache_resource(show_spinner=False)
def load_dlib_models():
    import dlib
    import face_recognition_models as models

    return (
        dlib.get_frontal_face_detector(),
        dlib.shape_predictor(models.pose_predictor_five_point_model_location()),
        dlib.face_recognition_model_v1(models.face_recognition_model_location()),
        threading.Lock(),
    )


def decode(data):
    if not data or len(data) > 12_000_000:
        raise ValueError("Use a photo under 12 MB.")
    with Image.open(BytesIO(data)) as im:
        if (
            im.format not in ("JPEG", "PNG")
            or im.width * im.height > 16_000_000
            or getattr(im, "is_animated", False)
        ):
            raise ValueError("Choose one still JPEG or PNG up to 16 megapixels.")
        image = ImageOps.exif_transpose(im).convert("RGB")
        image.thumbnail((2200, 2200))
        return np.asarray(image).copy()


def _clear(chip):
    """Check the aligned face, not a sharp background or the edges of a crop."""
    gray = chip[25:-25, 25:-25].mean(axis=2, dtype=np.float32)
    if gray.std() < 12 or np.mean((gray <= 3) | (gray >= 252)) > 0.30:
        return False
    edges = (
        4 * gray[1:-1, 1:-1]
        - gray[:-2, 1:-1]
        - gray[2:, 1:-1]
        - gray[1:-1, :-2]
        - gray[1:-1, 2:]
    )
    return edges.std() >= 3.0


def _chip(image, box, landmarks, *, single):
    import dlib

    height, width = image.shape[:2]
    if min(box.width(), box.height()) < (96 if single else 60):
        return None
    if (
        box.left() < 0
        or box.top() < 0
        or box.right() >= width
        or box.bottom() >= height
    ):
        return None
    shape = landmarks(image, box)
    # The five-point model supplies two corners per eye, then the nose.
    points = np.array([(p.x, p.y) for p in shape.parts()], dtype=float)
    right, left = points[:2].mean(axis=0), points[2:4].mean(axis=0)
    dx, dy = right - left
    if dx < 0.22 * box.width() or abs(dy) > 0.45 * dx:
        return None
    if abs(points[4, 0] - (right[0] + left[0]) / 2) > 0.38 * dx:
        return None
    chip = dlib.get_face_chip(image, shape, size=150, padding=0.25)
    return chip if _clear(chip) else None


def _single_box(image, detector):
    # Count detections BEFORE filtering quality. A tiny or blurry second face
    # must block the whole capture even if the larger one is perfectly clear.
    native = detector(image, 0)
    message = "The image needs exactly one clear face."
    if len(native) != 1:
        raise ValueError(message)
    # Bound the upsampled detector's memory on high-resolution uploads.
    small = Image.fromarray(image)
    small.thumbnail((1200, 1200))
    extra = detector(np.ascontiguousarray(small), 1)
    if len(extra) != 1:
        raise ValueError(message)
    # If each scale found a different person, the counts alone would agree.
    a, b = native[0], extra[0]
    scale = small.width / image.shape[1]
    delta = math.hypot(
        a.center().x * scale - b.center().x, a.center().y * scale - b.center().y
    )
    if delta > 0.30 * min(a.width() * scale, b.width()):
        raise ValueError(message)
    return a


def _group_boxes(image, detector):
    """Keep the full frame for large faces and scan overlapping tiles for back rows."""
    height, width = image.shape[:2]
    if max(height, width) <= 1200:
        return detector(image, 1)
    import dlib

    boxes = list(detector(image, 0))
    # A halo gives a face on a tile boundary enough surrounding pixels.
    # Keep only centers in the tile interior. Never merge close classmates.
    step, halo = 900, 100
    for top in range(0, height, step):
        for left in range(0, width, step):
            x, y = max(0, left - halo), max(0, top - halo)
            tile = np.ascontiguousarray(
                image[y : top + step + halo, x : left + step + halo]
            )
            for box in detector(tile, 1):
                if not 60 <= min(box.width(), box.height()) <= 110:
                    continue
                cx, cy = x + box.center().x, y + box.center().y
                if not (left <= cx < left + step and top <= cy < top + step):
                    continue
                if any(
                    math.hypot(b.center().x - cx, b.center().y - cy)
                    < 0.4 * min(b.width(), box.width())
                    for b in boxes
                ):
                    continue
                boxes.append(
                    dlib.rectangle(
                        x + box.left(), y + box.top(), x + box.right(), y + box.bottom()
                    )
                )
                if len(boxes) > 120:
                    raise ValueError("Split this class into smaller groups.")
    return boxes


def get_face_embeddings(image_np, *, include_rejected=False):
    """Encode classroom faces in small batches. Keep rejected slots for reporting."""
    if (
        image_np.ndim != 3
        or image_np.shape[2] != 3
        or image_np.dtype != np.uint8
        or min(image_np.shape[:2]) < 1
        or max(image_np.shape[:2]) > 2200
    ):
        raise ValueError("Expected a bounded RGB image.")
    image = np.ascontiguousarray(image_np)
    detector, landmarks, encoder, lock = load_dlib_models()
    with lock:
        boxes = _group_boxes(image, detector)
        if len(boxes) > 120:
            raise ValueError("Split this class into smaller groups.")
        output = [None] * len(boxes)
        for start in range(0, len(boxes), 8):
            chips, indices = [], []
            for index in range(start, min(start + 8, len(boxes))):
                chip = _chip(image, boxes[index], landmarks, single=False)
                if chip is not None:
                    chips.append(chip)
                    indices.append(index)
            if chips:
                vectors = encoder.compute_face_descriptor(chips, 0)
                for index, vector in zip(indices, vectors, strict=True):
                    output[index] = list(vector)
    return output if include_rejected else [v for v in output if v is not None]


def one_face(data):
    """Enrollment and account verification use the same strict capture checks."""
    image = decode(data)
    detector, landmarks, encoder, lock = load_dlib_models()
    with lock:
        box = _single_box(image, detector)
        chip = _chip(image, box, landmarks, single=True)
        if chip is None:
            raise ValueError("Move closer, face the camera and check the lighting.")
        original, mirrored = encoder.compute_face_descriptor(
            [chip, np.ascontiguousarray(chip[:, ::-1])], 0
        )
    # A stability check, not liveness detection. Keep the original descriptor
    # so existing 128-value enrollment templates need no migration.
    drift = math.dist(original, mirrored)
    if not math.isfinite(drift) or drift > 0.30:
        raise ValueError("Retake the photo with the full face clearly visible.")
    return list(original)
