"""Only fictional students, isolated from the hosted app."""

from unittest import TestCase
from src.database import student_pass
from src.database.auth import check_session
from src.database.config import Settings
from src.database.db import Conflict, Store


class StudentPass(TestCase):
    def setUp(self):
        self.db = Store()
        self.cfg = Settings(demo=False, teachers=("owner@example.invalid",))
        self.db.register("t", self.cfg.teachers[0], "Teacher", "teacher")
        self.sid = self.db.create_subject("t", "Example", "CODE", "A")
        self.invite = self.db.subjects("t")[0]["invite"]

    def create(self, roll="cs-2"):
        return student_pass.enroll(
            self.cfg, self.db, self.invite.lower(), "Example Student", roll
        )

    def test_student_session(self):
        code = self.create()
        row, token, until = student_pass.sign_in(
            self.cfg, self.db, code.lower().replace("-", "")
        )
        self.assertNotIn(code, str(self.db.list("SELECT * FROM people")))
        self.assertNotIn(code, str(self.db.roster("t", self.sid, 0)))
        self.assertEqual(row["role"], "student")
        session = dict(uid=row["id"], role="student", until=until, access=token)
        self.assertEqual(check_session(self.cfg, self.db, session), row)
        for change in (
            dict(until=0),
            dict(access=""),
            dict(access=row["id"]),
            dict(role="teacher"),
            dict(uid="t", role="teacher"),
            dict(demo=True),
        ):
            self.assertIsNone(check_session(self.cfg, self.db, {**session, **change}))
        for bad in (self.invite, row["email"], row["id"], "A" * 32, "cs-2"):
            with self.assertRaises(PermissionError):
                student_pass.sign_in(self.cfg, self.db, bad)
        with self.assertRaises(PermissionError):
            student_pass.sign_in(Settings(), self.db, code)
        with self.assertRaises(PermissionError):
            self.db.create_subject(row["id"], "Extra", "TEST", "X")

    def test_duplicate_and_invalid_requests(self):
        for roll in ("", "a@b.co", "a%", "X_Y", "=1+2", "0" * 25):
            with self.assertRaises(Conflict):
                self.create(roll)
        with self.assertRaises(Conflict):
            student_pass.enroll(self.cfg, self.db, "F" * 12, "No class", "123")
        self.assertEqual(len(self.db.list("SELECT * FROM people")), 1)
        code = self.create()
        with self.assertRaises(Conflict):
            self.create("CS-2")
        row, _, _ = student_pass.sign_in(self.cfg, self.db, code)
        self.assertEqual(self.db.join(row["id"], self.invite), 0)
        self.assertEqual(len(self.db.list("SELECT * FROM people")), 2)
        self.assertEqual(len(self.db.roster("t", self.sid, 0)), 1)
        self.assertFalse(self.db.roster("t", self.sid))

    def test_removed_pass_cannot_view_marks_and_rejoin_needs_approval(self):
        row, _, _ = student_pass.sign_in(self.cfg, self.db, self.create())
        uid = row["id"]
        self.db.membership("t", self.sid, uid, "approve")
        self.db.save("t", self.sid, "2026-12-01", 1, {uid: True})
        another, _, _ = student_pass.sign_in(self.cfg, self.db, self.create("cs-3"))
        self.assertFalse(self.db.history(another["id"]))
        self.assertEqual(len(self.db.history(uid)), 1)
        self.db.membership("t", self.sid, uid, "remove")
        self.assertFalse(self.db.history(uid))
        self.db.join(uid, self.invite)
        self.assertFalse(self.db.history(uid))
        self.db.membership("t", self.sid, uid, "approve")
        self.assertEqual(len(self.db.history(uid)), 1)
        self.assertEqual(len(self.db.records("t", self.sid)), 1)
