"""Teacher-authorized pass rotation. Only the requesting Streamlit session holds the secrets."""

from dataclasses import dataclass
from hashlib import sha256
import re
import secrets
import time

from .student_pass import _issue, _principal
from .db import PASS_PREFIX, Conflict


@dataclass(frozen=True, repr=False)
class Ticket:
    reference: str
    token: str
    code: str
    expires: int


def request(db, invite, roll):
    invite, roll = invite.strip().upper(), roll.strip().upper()
    if not re.fullmatch("[A-F0-9]{12}", invite) or not re.fullmatch(
        "[A-Z0-9][A-Z0-9.-]{0,23}", roll
    ):
        raise Conflict("Check your class code and roll number.")
    now = int(time.time())
    ticket = Ticket(
        secrets.token_hex(5).upper(), secrets.token_urlsafe(32), _issue(), now + 900
    )
    with db.tx() as q:
        row = q(
            """SELECT m.student,m.subject FROM subjects s JOIN members m ON m.subject=s.id
            JOIN people p ON p.id=m.student WHERE s.invite=? AND m.approved=1
            AND p.role='student' AND p.id LIKE ? AND p.email LIKE ?"""
            + (" FOR UPDATE OF s,p" if db.dsn else ""),
            invite,
            PASS_PREFIX + "%",
            roll + " · %",
        ).fetchone()
        # Give the same receipt for missing, unapproved and throttled accounts.
        if row:
            uid = row["student"]
            q(
                "DELETE FROM pass_recovery_requests WHERE student=? AND expires_at<=?",
                uid,
                now,
            )
            if (
                q(
                    "SELECT count(*) AS n FROM pass_recovery_requests WHERE student=? AND status='pending'",
                    uid,
                ).fetchone()["n"]
                < 3
            ):
                q(
                    """INSERT INTO pass_recovery_requests(id,subject,student,token_hash,proposed_hash,created_at,expires_at)
                VALUES(?,?,?,?,?,?,?)""",
                    ticket.reference,
                    row["subject"],
                    uid,
                    sha256(ticket.token.encode()).hexdigest(),
                    _principal(ticket.code),
                    now,
                    ticket.expires,
                )
    return ticket


def pending(db, teacher, sid):
    return db.list(
        """SELECT r.id,p.name,p.email FROM pass_recovery_requests r
        JOIN subjects s ON r.subject=s.id JOIN people p ON p.id=r.student
        JOIN members m ON m.student=r.student AND m.subject=r.subject
        WHERE r.subject=? AND s.teacher=? AND m.approved=1 AND r.status='pending'
        AND r.expires_at>? ORDER BY r.created_at,r.id""",
        sid,
        teacher,
        int(time.time()),
    )


def decide(db, teacher, sid, reference, approve):
    with db.tx() as q:
        db._owner(q, teacher, sid, True)
        # Serialize competing approvals across all subjects for the same account.
        row = q(
            """SELECT r.student,r.proposed_hash FROM pass_recovery_requests r
          JOIN people p ON p.id=r.student JOIN members m ON m.subject=r.subject AND m.student=r.student
          WHERE r.id=? AND r.subject=? AND m.approved=1"""
            + (" FOR UPDATE OF p" if db.dsn else ""),
            reference,
            sid,
        ).fetchone()
        if (
            not row
            or not q(
                """UPDATE pass_recovery_requests SET status=? WHERE id=? AND status='pending'
            AND expires_at>?""",
                "approved" if approve else "rejected",
                reference,
                int(time.time()),
            ).rowcount
        ):
            raise Conflict("This request is no longer available. Refresh requests.")
        if approve:
            q("DELETE FROM face_devices WHERE student=?", row["student"])
            q(
                """UPDATE pass_recovery_requests SET status='rejected' WHERE student=? AND id<>?
                AND status IN ('pending','approved')""",
                row["student"],
                reference,
            )
            q(
                """INSERT INTO student_credentials(student,pass_hash) VALUES(?,?)
                ON CONFLICT(student) DO UPDATE SET pass_hash=excluded.pass_hash""",
                row["student"],
                row["proposed_hash"],
            )


def claim(db, ticket):
    with db.tx() as q:
        args = (
            ticket.reference,
            sha256(ticket.token.encode()).hexdigest(),
            _principal(ticket.code),
        )
        if q(
            """UPDATE pass_recovery_requests SET status='claimed' WHERE id=? AND token_hash=?
            AND proposed_hash=? AND expires_at>? AND status='approved'
            AND EXISTS (SELECT 1 FROM student_credentials c WHERE c.student=pass_recovery_requests.student
            AND c.pass_hash=pass_recovery_requests.proposed_hash)""",
            *args,
            int(time.time()),
        ).rowcount:
            return ticket.code
        if (
            q(
                """SELECT 1 FROM pass_recovery_requests WHERE id=? AND token_hash=? AND proposed_hash=?
            AND status IN ('rejected','claimed')""",
                *args,
            ).fetchone()
            or ticket.expires <= time.time()
        ):
            raise Conflict(
                "This request was declined, already used or expired. Start again if needed."
            )
        return None


def cancel(db, ticket):
    """Withdraw a pending request when the student deliberately leaves."""
    with db.tx() as q:
        q(
            """UPDATE pass_recovery_requests SET status='rejected'
            WHERE id=? AND token_hash=? AND status='pending'""",
            ticket.reference,
            sha256(ticket.token.encode()).hexdigest(),
        )
