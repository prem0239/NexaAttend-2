"""Login decisions and classroom suggestions are intentionally separate."""

import math
from collections import Counter, defaultdict

import numpy as np


def _vector(values):
    if isinstance(values, (str, bytes, dict)) or len(values) != 128:
        raise ValueError("Expected a 128-dimensional dlib vector")
    result = tuple(float(n) for n in values)
    if not all(map(math.isfinite, result)) or not 1e-8 < math.hypot(*result) < 10:
        raise ValueError("Invalid face vector")
    return result


def _limit(value):
    x = float(value)
    if not 0 < x < 1:
        raise ValueError("Use a calibrated positive distance or margin")
    return x


def verify_linked_face(account_student_id, profile, faces, *, max_distance):
    """The account is authenticated elsewhere. Never search other profiles here."""
    if not isinstance(profile, dict) or account_student_id is None or faces is None:
        return False
    if profile.get("student_id") != account_student_id:
        return False
    try:
        if len(faces) != 1:
            return False
        distance = math.dist(_vector(faces[0]), _vector(profile.get("face_embedding")))
        return distance <= _limit(max_distance)
    except (TypeError, ValueError, OverflowError):
        return False


def match_photo(faces, roster, *, radius, gap):
    """Keep the single-photo API for callers and the interactive demo."""
    return match_photos({"photo": faces}, roster, radius=radius, gap=gap)["photo"]


def match_photos(photos, roster, *, radius, gap):
    """Match a batch with one validated gallery. Conflicting evidence needs review."""
    radius, gap = _limit(radius), _limit(gap)
    enrolled = {
        sid: _vector(p["face_embedding"])
        for sid, p in roster.items()
        if p.get("face_embedding") is not None
    }
    ids = list(enrolled)
    gallery = np.asarray(list(enrolled.values()))
    uncertain = set()
    candidates = defaultdict(Counter)
    observations = []
    for label, faces in photos.items():
        for face in faces:
            if face is None or not ids:
                continue
            distances = np.linalg.norm(gallery - _vector(face), axis=1)
            best = int(np.argmin(distances))
            if distances[best] > radius:
                continue
            close = np.flatnonzero(distances - distances[best] < gap)
            if len(close) > 1:
                uncertain.update(ids[i] for i in close)
                continue
            sid = ids[best]
            candidates[label][sid] += 1
            if candidates[label][sid] > 1:
                uncertain.add(sid)
            observations.append((sid, face))

    # The same face in two crops can land on different sides of a decision
    # boundary. Do not give two people credit for nearly identical evidence.
    if observations:
        vectors = np.array([v for _, v in observations], dtype=float)
        near = min(0.22, radius / 2)
        for index, (sid, _) in enumerate(observations):
            others = np.linalg.norm(vectors[:index] - vectors[index], axis=1)
            for j in np.flatnonzero(others < near):
                other = observations[j][0]
                if other != sid:
                    uncertain.update((sid, other))

    results = {}
    for label, faces in photos.items():
        hits = set(candidates[label]) - uncertain
        results[label] = (hits, uncertain.copy(), len(faces) - len(hits))
    return results


def review_rows(roster, photo_results, voice_ids=()):
    sources = defaultdict(set)
    flags = set()
    for label, (hits, unsure, _) in photo_results.items():
        flags.update(unsure)
        for sid in hits:
            sources[sid].add(label)
    confirmed_faces = set(sources) - flags
    for sid in voice_ids:
        sources[sid].add("Voice")
    rows = []
    for sid, person in sorted(roster.items()):
        evidence = sorted(sources[sid])
        if sid in flags:
            evidence.append("Ambiguous face")
        status = "Present" if sid in confirmed_faces else "Review"
        rows.append(
            {
                "ID": sid,
                "Student": str(person["name"]),
                "Evidence": " + ".join(evidence) or "No match",
                "Status": status,
            }
        )
    return rows


def decisions(edited_rows, roster):
    marks = {}
    for row in edited_rows:
        sid = int(row["ID"])
        status = row["Status"]
        if sid in marks or status not in ("Present", "Absent"):
            raise ValueError("Resolve all review rows and check duplicate IDs.")
        marks[sid] = status == "Present"
    if not marks or set(marks) != set(roster):
        raise ValueError("The student list changed. Reload this lecture.")
    return [{"student_id": sid, "is_present": marks[sid]} for sid in sorted(marks)]


def sample_vectors(offset):
    """Synthetic values for tests and preview only. These are not student data."""
    return [1.0, float(offset)] + [0.0] * 126
