"""dlib extraction from Prem's original pipeline. No student data in model caches."""

import threading
from io import BytesIO
import numpy as np
from PIL import Image, ImageOps
import streamlit as st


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
    if len(data) > 12_000_000:
        raise ValueError("Use a photo under 12 MB.")
    with Image.open(BytesIO(data)) as im:
        if im.format not in ("JPEG", "PNG") or im.width * im.height > 16_000_000:
            raise ValueError("Choose a JPEG or PNG up to 16 megapixels.")
        image = ImageOps.exif_transpose(im).convert("RGB")
        image.thumbnail((2200, 2200))
        return np.asarray(image).copy()


def get_face_embeddings(image_np):
    detector, landmarks, encoder, lock = load_dlib_models()
    image = np.ascontiguousarray(image_np, dtype=np.uint8)
    with lock:
        boxes = detector(image, 0)
        if not boxes and max(image.shape[:2]) < 1200:
            boxes = detector(image, 1)
        if len(boxes) > 120:
            raise ValueError("Split this class into smaller groups.")
        return [
            np.asarray(
                encoder.compute_face_descriptor(image, landmarks(image, box), 1)
            ).tolist()
            for box in boxes
        ]


def one_face(data):
    vectors = get_face_embeddings(decode(data))
    if len(vectors) != 1:
        raise ValueError("The image needs exactly one clear face.")
    return vectors[0]
