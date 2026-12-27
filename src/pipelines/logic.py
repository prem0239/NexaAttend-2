"""Login decisions and classroom suggestions are intentionally separate."""

import math
from collections import defaultdict


def _vector(values):
    if isinstance(values, (str, bytes, dict)) or len(values) != 128:
        raise ValueError("Expected a 128-dimensional dlib vector")
    result = tuple(float(n) for n in values)
    if not all(map(math.isfinite, result)) or not any(result):
        raise ValueError("Invalid face vector")
    return result


def _limit(value):
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        raise ValueError("Use a calibrated positive distance or margin")
    return x


def verify_linked_face(account_student_id, profile, faces, *, max_distance):
    """The account is authenticated elsewhere. Never search other profiles here."""
    if not profile or account_student_id is None or len(faces) != 1:
        return False
    if profile.get("student_id") != account_student_id:
        return False
    try:
        distance = math.dist(_vector(faces[0]), _vector(profile.get("face_embedding")))
        return distance <= _limit(max_distance)
    except (TypeError, ValueError, OverflowError):
        return False


def unique_roster(records):
    by_id = {}
    duplicates = 0
    for item in records:
        sid = int(item["student_id"])
        if sid in by_id:
            duplicates += 1
            if item.get("name") != by_id[sid].get("name"):
                raise ValueError("Conflicting student names. Check the roster.")
        else:
            by_id[sid] = item
    return by_id, duplicates


def match_photo(faces, roster, *, radius, gap):
    """One face can suggest one enrolled student. Never resolve a tie by row order."""
    radius, gap = _limit(radius), _limit(gap)
    gallery = {}
    for sid, student in roster.items():
        if student.get("face_embedding") is not None:
            gallery[sid] = _vector(student["face_embedding"])
    candidates = defaultdict(int)
    uncertain = set()
    unmatched = 0
    for face in faces:
        query = _vector(face)
        ranked = sorted(
            (math.dist(query, saved), sid) for sid, saved in gallery.items()
        )
        if not ranked or ranked[0][0] > radius:
            unmatched += 1
            continue
        distance, sid = ranked[0]
        close = {i for d, i in ranked if d - distance < gap}
        if len(close) > 1:
            uncertain.update(close)
            unmatched += 1
        else:
            candidates[sid] += 1
    for sid, count in candidates.items():
        if count > 1:
            uncertain.add(sid)
            unmatched += count
    return set(candidates) - uncertain, uncertain, unmatched


def review_rows(roster, photo_results, voice_ids=()):
    sources = defaultdict(set)
    flags = set()
    for label, (hits, unsure, _) in photo_results.items():
        flags.update(unsure)
        for sid in hits:
            sources[sid].add(label)
    for sid in voice_ids:
        sources[int(sid)].add("Voice")
    rows = []
    for sid, person in sorted(roster.items()):
        evidence = sorted(sources[sid])
        if sid in flags:
            evidence.append("Ambiguous face")
        status = "Present" if sources[sid] and sid not in flags else "Review"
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
