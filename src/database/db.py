"""One isolated SQLite database per demo session, or a private PostgreSQL schema."""

import sqlite3
import json
import secrets
from contextlib import contextmanager
from datetime import date, datetime, timezone
from uuid import uuid4

from .provision import SCHEMA

PASS_PREFIX = "pass-v1:"


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, dsn="", *, local_test=False):
        self.dsn = dsn
        self.local_test = local_test
        if not dsn:
            self.mem = sqlite3.connect(":memory:", check_same_thread=False)
            self.mem.row_factory = sqlite3.Row
            self.mem.execute("PRAGMA foreign_keys=ON")
            self.mem.executescript(SCHEMA)

    def connect(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(
            self.dsn,
            sslmode="disable" if self.local_test else "require",
            row_factory=dict_row,
            connect_timeout=8,
            prepare_threshold=None,
        )

    def check_schema(self):
        """Validate the private tables without creating or modifying anything."""
        with self.tx() as q:
            q("""SELECT p.face_gate, s.invite, m.approved, l.period, a.present, c.pass_hash, r.token_hash
                 FROM people p, subjects s, members m, lectures l, marks a, student_credentials c, pass_recovery_requests r
                 WHERE false""")

    @contextmanager
    def tx(self):
        with self.connect() if self.dsn else self.mem as conn:
            if self.dsn:
                conn.execute("SET LOCAL search_path TO nexa_v2")

            def q(sql, *args):
                return conn.execute(sql.replace("?", "%s") if self.dsn else sql, args)

            yield q

    def list(self, sql, *args):
        with self.tx() as q:
            return [dict(x) for x in q(sql, *args).fetchall()]

    def get(self, sql, *args):
        rows = self.list(sql, *args)
        return rows[0] if rows else None

    def person(self, uid):
        return self.get(
            """SELECT id,name,email,role,face_gate,c.pass_hash FROM people p LEFT JOIN student_credentials c ON c.student=p.id WHERE p.id=?""",
            uid,
        )

    def register(self, uid, email, name, role):
        if not uid or not email or not name.strip() or len(name) > 80:
            raise ValueError("Missing profile fields")
        with self.tx() as q:
            q(
                "INSERT INTO people(id,email,name,role) VALUES(?,?,?,?) ON CONFLICT(id) DO NOTHING",
                uid,
                email.lower(),
                name.strip(),
                role,
            )
        row = self.person(uid)
        if row["email"] != email.lower() or row["role"] != role:
            raise PermissionError("Account information changed")
        return row

    def update_templates(self, uid, face=None, voice=None, gate=False, remove=False):
        with self.tx() as q:
            row = q(
                "SELECT face,voice FROM people WHERE id=? AND role='student'"
                + (" FOR UPDATE" if self.dsn else ""),
                uid,
            ).fetchone()
            if not row:
                raise PermissionError()
            f = json.dumps(face, allow_nan=False) if face is not None else row["face"]
            v = (
                json.dumps(voice, allow_nan=False)
                if voice is not None
                else row["voice"]
            )
            if remove:
                f = v = None
                gate = False
            if remove or face is not None:
                q("DELETE FROM face_devices WHERE student=?", uid)
            if gate and not f:
                raise ValueError("Photo required")
            q(
                "UPDATE people SET face=?,voice=?,face_gate=? WHERE id=?",
                f,
                v,
                int(gate),
                uid,
            )

    def create_subject(self, uid, name, code, section):
        name, code, section = (
            name.strip(),
            code.strip().upper(),
            section.strip().upper(),
        )
        if (
            not name
            or not code
            or not section
            or max(map(len, (name, code, section))) > 80
        ):
            raise ValueError("Complete all fields")
        sid = uuid4().hex
        with self.tx() as q:
            if not q(
                "SELECT 1 FROM people WHERE id=? AND role='teacher'", uid
            ).fetchone():
                raise PermissionError()
            if not q(
                """INSERT INTO subjects VALUES(?,?,?,?,?,?)
                     ON CONFLICT(teacher,code,section) DO NOTHING""",
                sid,
                uid,
                name,
                code,
                section,
                secrets.token_hex(6).upper(),
            ).rowcount:
                raise Conflict("This subject and section already exist.")
        return sid

    def subjects(self, uid):
        return self.list(
            """SELECT s.*,
        (SELECT COUNT(*) FROM members WHERE subject=s.id AND approved=1) AS enrolled,
        (SELECT COUNT(*) FROM lectures WHERE subject=s.id) AS total
        FROM subjects s WHERE teacher=? ORDER BY name,section""",
            uid,
        )

    def lock_invite(self, q, invite):
        subject = q(
            "SELECT id FROM subjects WHERE invite=?"
            + (" FOR UPDATE" if self.dsn else ""),
            invite.strip().upper(),
        ).fetchone()
        if not subject:
            raise Conflict("Check the class code with your teacher.")
        return subject["id"]

    def check_request(self, q, sid, account):
        # Called under the class lock, including on rejoin. Two simultaneous
        # requests for the same roll cannot create duplicate roster entries.
        if "@" not in account:
            roll = account.split(" · ")[0]
            if q(
                """SELECT 1 FROM members m JOIN people p ON p.id=m.student
                   WHERE m.subject=? AND p.email LIKE ? AND p.id LIKE ?""",
                sid,
                roll + " · %",
                PASS_PREFIX + "%",
            ).fetchone():
                raise Conflict(
                    "That roll number already has a place or request in this class. "
                    "Use your student pass or ask your teacher for help."
                )
        if (
            q(
                "SELECT count(*) AS n FROM members WHERE subject=? AND approved=0", sid
            ).fetchone()["n"]
            >= 200
        ):
            raise Conflict("Ask your teacher to review pending requests first.")

    def join(self, uid, invite):
        with self.tx() as q:
            sid = self.lock_invite(q, invite)
            person = q(
                "SELECT email FROM people WHERE id=? AND role='student'", uid
            ).fetchone()
            if not person:
                raise ValueError("Check the join code")
            if q(
                "SELECT 1 FROM members WHERE subject=? AND student=?", sid, uid
            ).fetchone():
                return 0
            self.check_request(q, sid, person["email"])
            return q(
                """INSERT INTO members(subject,student) VALUES(?,?)
                      ON CONFLICT(subject,student) DO NOTHING""",
                sid,
                uid,
            ).rowcount

    def _owner(self, q, uid, sid, lock=False):
        suffix = " FOR UPDATE" if lock and self.dsn else ""
        if not q(
            "SELECT 1 FROM subjects WHERE id=? AND teacher=?" + suffix, sid, uid
        ).fetchone():
            raise PermissionError()

    def membership(self, uid, sid, student, action):
        with self.tx() as q:
            if action == "leave":
                if uid != student:
                    raise PermissionError()
                q(
                    "SELECT id FROM subjects WHERE id=?"
                    + (" FOR UPDATE" if self.dsn else ""),
                    sid,
                ).fetchone()
            else:
                self._owner(q, uid, sid, True)
            if action == "approve":
                q(
                    "UPDATE members SET approved=1 WHERE student=? AND subject=?",
                    student,
                    sid,
                )
            elif action in ("leave", "remove"):
                q("DELETE FROM members WHERE student=? AND subject=?", student, sid)
            else:
                raise ValueError("Unknown action")

    def roster(self, uid, sid, approved=1, profiles=False):
        if profiles and not approved:
            raise PermissionError()
        more = ",p.face,p.voice" if profiles else ""
        with self.tx() as q:
            self._owner(q, uid, sid)
            return [
                dict(r)
                for r in q(
                    f"""SELECT p.id,p.name,p.email{more}
                    FROM people p JOIN members m ON m.student=p.id
                    WHERE subject=? AND approved=? ORDER BY p.name,p.id""",
                    sid,
                    approved,
                ).fetchall()
            ]

    def save(self, uid, sid, day, period, marks, *, reviewed_checkins=()):
        date.fromisoformat(day)
        if (
            type(period) is not int
            or not 1 <= period <= 24
            or not marks
            or any(type(v) != bool for v in marks.values())
        ):
            raise ValueError("Invalid lecture or unresolved status")
        with self.tx() as q:
            self._owner(q, uid, sid, True)
            inserted = q(
                """INSERT INTO lectures VALUES(?,?,?,?)
                   ON CONFLICT(subject,day,period) DO NOTHING""",
                sid,
                day,
                period,
                datetime.now(timezone.utc).isoformat(),
            ).rowcount
            if not inserted:
                old = {
                    r["student"]: bool(r["present"])
                    for r in q(
                        "SELECT student,present FROM marks WHERE subject=? AND day=? AND period=?",
                        sid,
                        day,
                        period,
                    ).fetchall()
                }
                if old != marks:
                    raise Conflict(
                        "This period already has different marks. Open Records to check it."
                    )
                return "already_saved"
            # The same class lock serializes check-in, review and final save.
            window = q(
                "SELECT expires_at FROM checkin_windows WHERE subject=? AND day=? AND period=?",
                sid,
                day,
                period,
            ).fetchone()
            if window:
                submissions = {
                    r["student"]
                    for r in q(
                        "SELECT student FROM student_checkins WHERE subject=? AND day=? AND period=?",
                        sid,
                        day,
                        period,
                    ).fetchall()
                }
                if window["expires_at"] or submissions != set(reviewed_checkins):
                    raise Conflict(
                        "Check-ins changed. Discard the draft and review attendance again."
                    )
                q(
                    "DELETE FROM checkin_windows WHERE subject=? AND day=? AND period=?",
                    sid,
                    day,
                    period,
                )
            enrolled = {
                r["student"]
                for r in q(
                    "SELECT student FROM members WHERE approved=1 AND subject=?", sid
                ).fetchall()
            }
            if set(marks) != enrolled:
                raise Conflict(
                    "The roster changed. Discard the draft and review this class again."
                )
            data = [
                (sid, day, period, student, int(present))
                for student, present in marks.items()
            ]
            sql = "INSERT INTO marks VALUES(?,?,?,?,?)"
            with_cursor = q("SELECT 1").connection.cursor()
            try:
                with_cursor.executemany(
                    sql.replace("?", "%s") if self.dsn else sql, data
                )
            finally:
                with_cursor.close()
        return "saved"

    def records(self, uid, sid):
        with self.tx() as q:
            self._owner(q, uid, sid)
            return [
                dict(r)
                for r in q(
                    """SELECT m.day,m.period,p.name,p.email,m.present FROM marks m
                JOIN people p ON m.student=p.id WHERE m.subject=?
                ORDER BY m.day DESC,m.period DESC,p.name,p.id""",
                    sid,
                ).fetchall()
            ]

    def student_subjects(self, uid):
        return self.list(
            """SELECT s.id,s.name,s.code,s.section,m.approved FROM subjects s
             JOIN members m ON m.subject=s.id WHERE m.student=? ORDER BY s.name""",
            uid,
        )

    def history(self, uid):
        return self.list(
            """SELECT s.id,s.name,s.code,m.day,m.period,m.present
              FROM marks m JOIN subjects s ON s.id=m.subject WHERE m.student=?
              AND (m.student NOT LIKE ? OR EXISTS (
                  SELECT 1 FROM members a WHERE a.student=m.student AND a.subject=m.subject AND a.approved=1
              ))
              ORDER BY m.day DESC,m.period DESC""",
            uid,
            PASS_PREFIX + "%",
        )
