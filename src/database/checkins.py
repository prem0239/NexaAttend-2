"""Short-lived, teacher-opened check-ins. Only the teacher saves final marks."""

from datetime import datetime, timedelta, timezone
import secrets
import time
from .db import Conflict

IST = timezone(timedelta(hours=5, minutes=30))


def today():
    return datetime.now(IST).date().isoformat()


def open_window(db, teacher, sid, day, period):
    with db.tx() as q:
        db._owner(q, teacher, sid, True)
        if day != today() or type(period) is not int or not 1 <= period <= 24:
            raise Conflict("Choose today's date and a valid period.")
        if q(
            "SELECT 1 FROM lectures WHERE subject=? AND day=? AND period=?",
            sid,
            day,
            period,
        ).fetchone():
            raise Conflict("Attendance is already saved for this period.")
        if not q(
            "SELECT 1 FROM members WHERE subject=? AND approved=1", sid
        ).fetchone():
            raise Conflict("Approve students before opening check-in.")
        now = int(time.time())
        q(
            """INSERT INTO checkin_windows(subject,day,period,code,expires_at) VALUES(?,?,?,?,?)
             ON CONFLICT(subject,day,period) DO UPDATE SET code=excluded.code, expires_at=excluded.expires_at
             WHERE checkin_windows.expires_at<=?""",
            sid,
            day,
            period,
            secrets.token_hex(4).upper(),
            now + 300,
            now,
        )


def window(db, teacher, sid, day, period):
    return db.get(
        """SELECT w.code,w.expires_at,(SELECT count(*) FROM student_checkins c
                  WHERE c.subject=w.subject AND c.day=w.day AND c.period=w.period) AS total
                  FROM checkin_windows w JOIN subjects s ON s.id=w.subject
                  WHERE s.teacher=? AND w.subject=? AND w.day=? AND w.period=?""",
        teacher,
        sid,
        day,
        period,
    )


def submit(db, student, sid, code):
    with db.tx() as q:
        if not q(
            "SELECT 1 FROM subjects WHERE id=?" + (" FOR UPDATE" if db.dsn else ""), sid
        ).fetchone():
            raise Conflict("Check your class.")
        day = today()
        row = q(
            """SELECT w.period FROM checkin_windows w
              JOIN members m ON w.subject=m.subject
              WHERE w.subject=? AND w.day=? AND w.code=? AND w.expires_at>?
              AND m.student=? AND m.approved=1""",
            sid,
            day,
            code.strip().upper(),
            int(time.time()),
            student,
        ).fetchone()
        if not row:
            raise Conflict(
                "Check the attendance code and class. Ask your teacher if check-in is open."
            )
        period = row["period"]
        added = q(
            """INSERT INTO student_checkins(subject,day,period,student)
               VALUES(?,?,?,?) ON CONFLICT DO NOTHING""",
            sid,
            day,
            period,
            student,
        ).rowcount
        return period, bool(added)


def close_for_review(db, teacher, sid, day, period):
    with db.tx() as q:
        db._owner(q, teacher, sid, True)
        q(
            "UPDATE checkin_windows SET expires_at=0 WHERE subject=? AND day=? AND period=?",
            sid,
            day,
            period,
        )
        return {
            r["student"]
            for r in q(
                "SELECT student FROM student_checkins WHERE subject=? AND day=? AND period=?",
                sid,
                day,
                period,
            ).fetchall()
        }


def student_status(db, uid):
    """Return only timing and this student's submission status, never the code."""
    rows = db.list(
        """SELECT w.subject, w.period, w.expires_at,
                  CASE WHEN c.student IS NULL THEN 0 ELSE 1 END AS submitted
           FROM checkin_windows w
           JOIN members m ON m.subject=w.subject AND m.student=? AND m.approved=1
           LEFT JOIN student_checkins c ON c.student=m.student AND c.subject=w.subject
             AND c.day=w.day AND c.period=w.period
           WHERE w.day=? AND (w.expires_at>? OR c.student IS NOT NULL)
           ORDER BY w.period""",
        uid,
        today(),
        int(time.time()),
    )
    by_class = {}
    for row in rows:
        by_class.setdefault(row["subject"], []).append(row)
    return by_class
