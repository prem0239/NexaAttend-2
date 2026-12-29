from unittest import TestCase
from unittest.mock import patch
from src.database import checkins
from src.database.db import Conflict, Store


class Checkins(TestCase):
    def setUp(self):
        self.db = db = Store()
        for uid in ("t", "a", "b"):
            db.register(
                uid,
                uid + "@example.invalid",
                uid,
                "teacher" if uid == "t" else "student",
            )
        sid = db.create_subject("t", "Test", "CS", "A")
        self.scope = (db, "t", sid, checkins.today(), 1)
        self.sid = sid
        for uid in ("a", "b"):
            db.join(uid, db.subjects("t")[0]["invite"])
        db.membership("t", sid, "a", "approve")
        checkins.open_window(*self.scope)
        self.code = checkins.window(*self.scope)["code"]

    def test_access_and_expiry(self):
        db, sid = self.db, self.sid
        with self.assertRaises(PermissionError):
            checkins.open_window(db, "a", sid, checkins.today(), 1)
        with self.assertRaises(Conflict):
            checkins.open_window(db, "t", sid, "2001-01-01", 1)
        for student, code in [("b", self.code), ("a", "bad"), ("t", self.code)]:
            with self.assertRaises(Conflict):
                checkins.submit(db, student, sid, code)
        with patch(
            "src.database.checkins.time.time",
            return_value=checkins.window(*self.scope)["expires_at"],
        ):
            with self.assertRaises(Conflict):
                checkins.submit(db, "a", sid, self.code)
        self.assertFalse(checkins.close_for_review(*self.scope))

    def test_reopen_review_and_override(self):
        db, sid = self.db, self.sid
        self.assertEqual(checkins.submit(db, "a", sid, self.code), (1, True))
        seen = checkins.close_for_review(*self.scope)
        with self.assertRaises(Conflict):
            checkins.submit(db, "a", sid, self.code)
        checkins.open_window(*self.scope)
        self.assertEqual(checkins.window(*self.scope)["total"], 1)
        with self.assertRaises(Conflict):
            db.save(*self.scope[1:], {"a": True}, reviewed_checkins=seen)
        checkins.close_for_review(*self.scope)
        with self.assertRaises(Conflict):
            db.save(*self.scope[1:], {"a": True})
        db.save(*self.scope[1:], {"a": False}, reviewed_checkins=seen)
        self.assertEqual(db.history("a")[0]["present"], 0)
        self.assertFalse(db.list("SELECT * FROM student_checkins"))
        with self.assertRaises(Conflict):
            checkins.open_window(*self.scope)

    def test_student_status_exposes_no_code(self):
        db = self.db
        self.assertFalse(checkins.student_status(db, "b"))
        shown = checkins.student_status(db, "a")[self.sid]
        self.assertEqual(shown[0]["submitted"], 0)
        self.assertNotIn("code", shown[0])
        checkins.submit(db, "a", self.sid, self.code)
        checkins.close_for_review(*self.scope)
        self.assertEqual(checkins.student_status(db, "a")[self.sid][0]["submitted"], 1)
        db.save(*self.scope[1:], {"a": True}, reviewed_checkins={"a"})
        self.assertFalse(checkins.student_status(db, "a"))
