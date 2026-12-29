"""Student access without email. Only the student sees the generated pass.

Use a separate principal namespace from Supabase UUIDs. A public roll number
and reference identify the student to a teacher. Neither can sign anyone in.
"""

import base64
from dataclasses import dataclass
from hashlib import sha256
import re
import secrets
import time

from .db import Conflict, PASS_PREFIX


@dataclass(frozen=True, repr=False)
class StudentSession:
    """Created only after a valid pass, held in server-side session state."""

    uid: str
    expires: int
    credential: str
    device_hash: str = ""


def _principal(code):
    text = code.strip().replace(" ", "").replace("-", "")
    if not re.fullmatch("[A-Za-z2-7]{32}", text):
        raise PermissionError()
    return PASS_PREFIX + sha256(text.upper().encode("ascii")).hexdigest()


def is_pass_student(person):
    return person["role"] == "student" and person["id"].startswith(PASS_PREFIX)


def _issue():
    # A machine-generated 160-bit secret, never a user-selected password.
    raw = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    return "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def enroll(cfg, db, invite, name, roll):
    if cfg.demo:
        raise PermissionError()
    name = " ".join(name.split())
    roll = roll.strip()
    invite = invite.strip().upper()
    if not name or len(name) > 80 or not name.isprintable():
        raise Conflict("Enter the full name on your class register.")
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9.-]{0,23}", roll):
        raise Conflict("Use letters, numbers, dots or hyphens for your roll number.")
    if not re.fullmatch("[A-F0-9]{12}", invite):
        raise Conflict("Check the class code with your teacher.")

    code = _issue()
    uid = _principal(code)
    # The existing unique account field holds a public label for these students.
    # It cannot be an email, and the reference is independent of the private pass.
    label = f"{roll.upper()} · {secrets.token_hex(4).upper()}"
    with db.tx() as q:
        subject = db.lock_invite(q, invite)
        db.check_request(q, subject, label)
        q(
            "INSERT INTO people(id,role,name,email) VALUES(?,'student',?,?)",
            uid,
            name,
            label,
        )
        q("INSERT INTO members(subject,student) VALUES(?,?)", subject, uid)
    return code


def sign_in(cfg, db, code):
    if cfg.demo:
        raise PermissionError()
    credential = _principal(code)
    person = db.get(
        """SELECT p.id,p.name,p.email,p.role,p.face_gate,c.pass_hash
        FROM people p LEFT JOIN student_credentials c ON c.student=p.id
        WHERE (p.id=? AND c.student IS NULL) OR c.pass_hash=?""",
        credential,
        credential,
    )
    if not person or not is_pass_student(person):
        raise PermissionError()
    # Streamlit stores the session server-side. Never persist the original code.
    expires = int(time.time()) + 2700
    return person, StudentSession(person["id"], expires, credential), expires
