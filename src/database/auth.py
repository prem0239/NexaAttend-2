"""Authenticate independently of face matching. Never share an auth client across sessions."""

import json
import time
from datetime import date, timedelta

from src.pipelines.logic import verify_linked_face

from .db import Store
from . import face_signin
from .student_pass import StudentSession, is_pass_student


def demo_store():
    db = Store()
    teacher = "demo-teacher"
    db.register(teacher, "teacher@example.invalid", "Prem Bhoi", "teacher")
    first = db.create_subject(teacher, "Data Science", "CS-601", "A")
    second = db.create_subject(teacher, "Machine Learning", "CS-602", "B")
    for i, name in enumerate(
        (
            "Asha Patel",
            "Dev Shah",
            "Isha Desai",
            "Jay Rao",
            "Meera Singh",
            "Nikhil Joshi",
        ),
        1,
    ):
        uid = f"demo-{i}"
        db.register(uid, name.split()[0].lower() + "@example.invalid", name, "student")
        for subject in db.subjects(teacher):
            db.join(uid, subject["invite"])
            db.membership(teacher, subject["id"], uid, "approve")
    for subject in (first, second):
        for d in range(1, 5):
            db.save(
                teacher,
                subject,
                (date.today() - timedelta(days=d)).isoformat(),
                1,
                {
                    f"demo-{i}": (i + d) % 5 != 0 or subject == second
                    for i in range(1, 7)
                },
            )
    return db


def client(cfg, *, storage=None):
    from supabase import ClientOptions, create_client

    # Each request authenticates independently. Do not retain a refresh timer
    # or a persisted SDK session after a user leaves the Streamlit workspace.
    options = ClientOptions(
        auto_refresh_token=False, persist_session=False, flow_type="pkce"
    )
    if storage is not None:
        options.storage = storage
    return create_client(cfg.url, cfg.public_key, options=options)


def authenticate(cfg, db, email, password):
    if cfg.demo:
        raise PermissionError()
    auth = client(cfg).auth
    result = auth.sign_in_with_password({"email": email.strip(), "password": password})
    if not result.session or not result.user or not result.user.email_confirmed_at:
        raise PermissionError()
    user = result.user
    uid = str(user.id)
    mail = user.email.strip().lower()
    name = (
        str((user.user_metadata or {}).get("display_name", "")).strip()[:80]
        or mail.split("@")[0]
    )
    role = "teacher" if mail in cfg.teachers else "student"
    account = db.register(uid, mail, name, role)
    return (
        account,
        result.session.access_token,
        min(int(result.session.expires_at), int(time.time()) + 2700),
    )


def check_session(cfg, db, session):
    if not session or session["until"] <= time.time():
        return None
    person = db.person(session["uid"])
    if not person or person["role"] != session["role"]:
        return None
    if cfg.demo:
        return person if session.get("demo") is True else None
    if session.get("demo") or (person["role"] == "teacher") != (
        person["email"] in cfg.teachers
    ):
        return None
    access = session.get("access")
    if is_pass_student(person):
        if (
            not isinstance(access, StudentSession)
            or access.uid != person["id"]
            or getattr(access, "credential", None)
            != (person["pass_hash"] or person["id"])
            or access.expires <= time.time()
        ):
            return None
        if getattr(access, "device_hash", "") and not face_signin.active(
            cfg, db, person["id"], access.device_hash
        ):
            return None
        return person
    if not isinstance(access, str) or not access:
        return None
    if time.time() - session.get("checked", 0) > 90:
        response = client(cfg).auth.get_user(session["access"])
        u = response.user if response else None
        if (
            not u
            or str(u.id) != person["id"]
            or u.email.lower() != person["email"]
            or not u.email_confirmed_at
        ):
            return None
        session["checked"] = time.time()
    return person


def confirm_face(db, uid, faces, radius):
    record = db.get(
        "SELECT id,face FROM people WHERE id=? AND role='student' AND face_gate=1", uid
    )
    if not record or not record["face"]:
        return False
    return verify_linked_face(
        uid,
        {"student_id": record["id"], "face_embedding": json.loads(record["face"])},
        faces,
        max_distance=radius,
    )
