"""One approved pass account per browser. A face never selects an account."""

from hashlib import sha256
import json
import re
import secrets
import time

from .student_pass import StudentSession, is_pass_student
from .db import Conflict
from src.pipelines.face_pipeline import one_face
from src.pipelines.logic import verify_linked_face

DEVICE_LIFETIME = 30 * 86400


def _digest(token):
    if not isinstance(token, str) or not re.fullmatch("[a-f0-9]{64}", token):
        raise PermissionError()
    return sha256(token.encode("ascii")).hexdigest()


def link(cfg, db, access):
    """Only a fresh pass-authenticated session may enable the shortcut."""
    now = int(time.time())
    if (
        cfg.demo
        or not cfg.biometrics
        or not isinstance(access, StudentSession)
        or access.device_hash
        or access.expires <= now
    ):
        raise PermissionError()
    token = secrets.token_hex(32)
    with db.tx() as q:
        person = q(
            """SELECT p.id,p.role,p.face FROM people p
                  WHERE p.id=? AND EXISTS (SELECT 1 FROM members m
                  WHERE m.student=p.id AND m.approved=1)"""
            + (" FOR UPDATE" if db.dsn else ""),
            access.uid,
        ).fetchone()
        if not person or not is_pass_student(person) or not person["face"]:
            raise Conflict(
                "Save a face sample and get class approval before linking this browser."
            )
        credential = q(
            "SELECT pass_hash FROM student_credentials WHERE student=?", access.uid
        ).fetchone()
        if (credential["pass_hash"] if credential else access.uid) != access.credential:
            raise PermissionError()
        q("DELETE FROM face_devices WHERE student=?", access.uid)
        q(
            "INSERT INTO face_devices(student,device_hash,expires_at) VALUES(?,?,?)",
            access.uid,
            _digest(token),
            now + DEVICE_LIFETIME,
        )
    return token


def unlink(db, uid):
    with db.tx() as q:
        q("DELETE FROM face_devices WHERE student=?", uid)


def active(cfg, db, uid, digest):
    return (
        not cfg.demo
        and cfg.biometrics
        and bool(
            db.get(
                """SELECT 1 AS ok FROM face_devices d JOIN people p ON p.id=d.student
           WHERE d.student=? AND d.device_hash=? AND d.expires_at>? AND p.face IS NOT NULL
           AND EXISTS (SELECT 1 FROM members m WHERE m.student=d.student AND m.approved=1)""",
                uid,
                digest,
                int(time.time()),
            )
        )
    )


def sign_in(cfg, db, token, photo):
    if cfg.demo or not cfg.biometrics or not photo:
        raise PermissionError()
    digest = _digest(token)
    # Reserve an attempt before model inference. Reloading cannot reset the counter.
    with db.tx() as q:
        if not q(
            """UPDATE face_devices SET failures=failures+1
             WHERE device_hash=? AND expires_at>? AND failures<3
             AND EXISTS (SELECT 1 FROM members m WHERE m.student=face_devices.student AND m.approved=1)""",
            digest,
            int(time.time()),
        ).rowcount:
            raise PermissionError()
        row = q(
            """SELECT p.id,p.role,p.face,d.expires_at FROM face_devices d
                 JOIN people p ON p.id=d.student WHERE d.device_hash=?""",
            digest,
        ).fetchone()
    if not row or not is_pass_student(row) or not row["face"]:
        raise PermissionError()
    uid = row["id"]
    try:
        candidate = one_face(photo)
        profile = json.loads(row["face"])
        ok = verify_linked_face(
            uid,
            {"student_id": uid, "face_embedding": profile},
            [candidate],
            max_distance=min(cfg.verify_radius, 0.40),
        )
    except (ValueError, OSError, TypeError) as exc:
        raise PermissionError() from exc
    # Reject an exact replay of the enrollment descriptor.
    if not ok or candidate == profile:
        raise PermissionError()
    with db.tx() as q:
        if not q(
            """UPDATE face_devices SET failures=0 WHERE device_hash=? AND student=? AND expires_at>?""",
            digest,
            uid,
            int(time.time()),
        ).rowcount:
            raise PermissionError()
    person = db.person(uid)
    if not person or not active(cfg, db, uid, digest):
        raise PermissionError()
    expires = min(int(time.time()) + 2700, row["expires_at"])
    return (
        person,
        StudentSession(uid, expires, person["pass_hash"] or uid, digest),
        expires,
    )
