"""Fictional accounts and descriptors only."""

from unittest import TestCase
from unittest.mock import patch

from src.database import face_signin as face, student_pass, pass_recovery
from src.database.auth import check_session
from src.database.config import Settings
from src.database.db import Store, Conflict
from src.pipelines.logic import sample_vectors as vector


class FaceAccess(TestCase):
    def setUp(self):
        self.db = db = Store()
        self.cfg = Settings(demo=False, biometrics=True)
        db.register("T", "teacher@example.invalid", "Teacher", "teacher")
        self.sid = db.create_subject("T", "Demo", "CS", "A")
        self.code = db.subjects("T")[0]["invite"]
        self.private = student_pass.enroll(self.cfg, db, self.code, "Alice", "101")
        self.person, self.access, _ = student_pass.sign_in(self.cfg, db, self.private)
        self.uid = self.person["id"]
        db.membership("T", self.sid, self.uid, "approve")
        db.update_templates(self.uid, face=vector(0.1))

    def login(self, token, x=0.13):
        with patch("src.database.face_signin.one_face", return_value=vector(x)):
            return face.sign_in(self.cfg, self.db, token, b"capture")

    def test_linked_identity_only(self):
        token = face.link(self.cfg, self.db, self.access)
        self.assertNotIn(token, str(self.db.list("SELECT * FROM face_devices")))
        other = student_pass.enroll(self.cfg, self.db, self.code, "Bob", "102")
        second = student_pass.sign_in(self.cfg, self.db, other)[0]["id"]
        self.db.membership("T", self.sid, second, "approve")
        self.db.update_templates(second, face=vector(0.9))
        with self.assertRaises(PermissionError):
            self.login(token, 0.9)
        with self.assertRaises(PermissionError):
            self.login(token, 0.1)
        person, access, until = self.login(token)
        self.assertEqual(person["id"], self.uid)
        session = dict(uid=self.uid, role="student", access=access, until=until)
        self.assertTrue(check_session(self.cfg, self.db, session))
        with self.assertRaises(PermissionError):
            face.link(self.cfg, self.db, access)
        self.assertFalse(check_session(Settings(demo=False), self.db, session))
        face.unlink(self.db, self.uid)
        self.assertIsNone(check_session(self.cfg, self.db, session))
        with self.assertRaises(PermissionError):
            self.login(token)

    def test_attempt_limit_and_expiry(self):
        token = face.link(self.cfg, self.db, self.access)
        with patch(
            "src.database.face_signin.one_face", side_effect=ValueError()
        ) as extract:
            for _ in range(4):
                with self.assertRaises(PermissionError):
                    face.sign_in(self.cfg, self.db, token, b"invalid")
            self.assertEqual(extract.call_count, 3)
        with self.assertRaises(PermissionError):
            self.login(token)
        new = face.link(self.cfg, self.db, self.access)
        with patch("src.database.face_signin.time.time", return_value=9999999999):
            with self.assertRaises(PermissionError):
                self.login(new)
        with self.assertRaises(PermissionError):
            self.login("not a device")
        self.assertTrue(self.login(new))

    def test_revoke_when_profile_or_pass_changes(self):
        for change in ["photo", "remove", "recover"]:
            self.db.update_templates(self.uid, face=vector(0.1))
            token = face.link(self.cfg, self.db, self.access)
            if change == "recover":
                ticket = pass_recovery.request(self.db, self.code, "101")
                pass_recovery.decide(self.db, "T", self.sid, ticket.reference, True)
                with self.assertRaises(PermissionError):
                    face.link(self.cfg, self.db, self.access)
            elif change == "photo":
                self.db.update_templates(self.uid, face=vector(0.11))
            else:
                self.db.update_templates(self.uid, remove=True)
            with self.assertRaises(PermissionError):
                self.login(token)

    def test_only_approved_and_enabled(self):
        with self.assertRaises(PermissionError):
            face.link(Settings(demo=False), self.db, self.access)
        token = face.link(self.cfg, self.db, self.access)
        self.db.membership("T", self.sid, self.uid, "remove")
        with self.assertRaises(PermissionError):
            self.login(token)
        with self.assertRaises(Conflict):
            face.link(self.cfg, self.db, self.access)
