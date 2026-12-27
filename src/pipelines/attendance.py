import json
from hashlib import sha256
from .logic import match_photo, review_rows, sample_vectors
from .face_pipeline import get_face_embeddings, decode
from .voice_pipeline import process_bulk_audio


def classroom(records, images, audio, cfg, sample=False):
    """Use compact review numbers so email and database IDs stay out of exported state."""
    if len(images) > 8:
        raise ValueError("Limit each batch to eight photos.")
    roster = {
        i: dict(
            name=r["name"],
            face_embedding=json.loads(r["face"]) if r.get("face") else None,
        )
        for i, r in enumerate(records, 1)
    }
    photos = {}
    repeats = 0
    voices = set()
    if sample:
        # Fictional demo. Known demo IDs only. Never mark an added account by row position.
        offsets = {
            "demo-1": 0.10,
            "demo-2": 0.40,
            "demo-3": 0.72,
            "demo-4": 1.0,
            "demo-5": 1.04,
            "demo-6": 1.45,
        }
        for i, r in enumerate(records, 1):
            if r["id"] in offsets:
                roster[i]["face_embedding"] = sample_vectors(offsets[r["id"]])
            if r["id"] in ("demo-2", "demo-6"):
                voices.add(i)
        for label, values in (("Photo 1", [0.1, 0.4, 1.02]), ("Photo 2", [0.1, 0.72])):
            photos[label] = match_photo(
                [sample_vectors(x) for x in values], roster, radius=0.09, gap=0.03
            )
    elif images or audio:
        if not cfg.biometrics or cfg.demo:
            raise PermissionError("Biometric processing disabled.")
        seen = set()
        for i, raw in enumerate(images, 1):
            digest = sha256(raw).digest()
            if digest in seen:
                repeats += 1
                continue
            seen.add(digest)
            faces = get_face_embeddings(decode(raw))
            photos[f"Photo {i}"] = match_photo(
                faces, roster, radius=cfg.face_radius, gap=cfg.face_gap
            )
        if audio:
            candidates = {
                i: json.loads(r["voice"])
                for i, r in enumerate(records, 1)
                if r.get("voice")
            }
            voices = process_bulk_audio(audio, candidates, cfg.voice_similarity)
    rows = review_rows(roster, photos, voices)
    for row in rows:
        i = row["ID"]
        row["Account"] = records[i - 1]["email"]
        if row["Evidence"] == "Voice":
            row["Status"] = "Review"
    return rows, sum(v[2] for v in photos.values()), repeats
