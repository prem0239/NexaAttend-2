"""Exercise the school UI with simulated Supabase responses and isolated storage."""

import time
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from src.database.config import Settings
from src.database.db import Store


class School(TestCase):
    def setUp(self):
        self.store = Store()
        self.owner = "teacher@example.invalid"
        self.student = "student@example.invalid"
        self.url = "https://school.example.invalid"
        cfg = Settings(
            demo=False, teachers=(self.owner,), public_url=self.url, dsn="test-school"
        )
        for target, replacement in (
            ("src.database.config.read_config", lambda: cfg),
            ("src.database.db.Store", lambda _: self.store),
        ):
            context = patch(target, replacement)
            context.start()
            self.addCleanup(context.stop)
        context = patch("src.database.auth.client")
        self.auth = context.start().return_value.auth
        self.addCleanup(context.stop)
        context = patch("src.screens.home_screen.client")
        self.signup = context.start().return_value.auth.sign_up
        self.addCleanup(context.stop)
        from streamlit import cache_resource

        cache_resource.clear()
        self.addCleanup(cache_resource.clear)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=15
        ).run()
        self.assertFalse(self.app.error or self.app.exception)

    def submit(self, label, locked=False):
        a = self.app
        next(b for b in a.button if b.label == label).click().run()
        self.assertFalse(a.exception)
        if locked:
            self.assertIn("Face checks are unavailable", a.error[0].value)
        else:
            self.assertFalse(a.error, [e.value for e in a.error])

    def login(self, email, locked=False):
        self.app.radio[0].set_value("Teacher sign in").run()
        user = SimpleNamespace(
            id=email.split("@")[0],
            email=email,
            email_confirmed_at="yes",
            user_metadata={"role": "teacher"},
        )
        self.auth.sign_in_with_password.return_value = SimpleNamespace(
            user=user,
            session=SimpleNamespace(access_token="mock", expires_at=time.time() + 3000),
        )
        self.app.text_input[0].set_value(email)
        self.app.text_input[1].set_value("mock credential")
        self.submit("Sign in", locked=locked)

    def test_registration(self):
        a = self.app
        a.radio[0].set_value("Teacher sign in").run()
        a.checkbox[0].check().run()
        for box, value in zip(a.text_input, ["Example", self.owner, "mock credential"]):
            box.set_value(value)
        self.submit("Create account")
        self.assertEqual(
            self.signup.call_args.args[0]["options"]["email_redirect_to"], self.url
        )
        self.assertFalse(self.store.list("SELECT * FROM people"))
        self.assertNotIn("session", a.session_state)

        self.assertFalse(a.checkbox[0].value)
        self.assertIn("confirmation link", a.info[0].value)
        self.assertIn("Already registered?", a.info[0].value)
        self.assertFalse(a.success)
        self.assertEqual([field.value for field in a.text_input], ["", ""])

    def test_email_errors_do_not_open_a_session(self):
        from supabase_auth.errors import AuthApiError

        a = self.app
        a.radio[0].set_value("Teacher sign in").run()
        a.checkbox[0].check().run()
        for error, expected in (
            ("email_address_not_authorized", "check email delivery"),
            ("over_email_send_rate_limit", "try again later"),
        ):
            self.signup.side_effect = AuthApiError("private error details", 400, error)
            for field, value in zip(
                a.text_input, ["Example", self.owner, "mock credential"]
            ):
                field.set_value(value)
            a.button[0].click().run()
            self.assertFalse(a.exception or a.success)
            self.assertNotIn("session", a.session_state)
            self.assertTrue(a.checkbox[0].value)
            notice = (list(a.error) + list(a.warning))[0].value
            self.assertIn(expected, notice)
            self.assertNotIn("private error details", notice)

    def test_face_gate_blocks_workspace_until_verified(self):
        a = self.app
        self.store.register("student", self.student, "Student", "student")
        self.store.update_templates("student", face=[0.5] * 128, gate=True)
        self.login(self.student, locked=True)
        self.assertNotIn("session", a.session_state)
        self.assertIn("pending", a.session_state)
        self.assertFalse(a.dataframe)
        self.submit("Cancel")
        self.assertNotIn("pending", a.session_state)
        self.assertNotIn("session", a.session_state)

    def test_two_accounts(self):
        a = self.app
        self.login(self.owner)
        for box, value in zip(a.text_input, ["Python", "CS", "A"]):
            box.set_value(value)
        self.submit("Create subject")
        subject = self.store.subjects("teacher")[0]
        self.submit("Sign out")
        self.login(self.student)
        self.assertEqual(a.session_state["session"]["role"], "student")
        a.radio[0].set_value("Join a class").run()
        a.text_input[0].set_value(subject["invite"])
        self.submit("Request enrollment")
        self.assertEqual(self.store.roster("teacher", subject["id"]), [])
        self.submit("Sign out")
        self.login(self.owner)
        a.radio[0].set_value("Classes").run()
        self.submit("Approve")
        a.radio[0].set_value("Attendance").run()
        self.submit("Review attendance")
        a.session_state[a.dataframe[0].key] = {
            "edited_rows": {"0": {"Status": "Present"}},
            "added_rows": [],
            "deleted_rows": [],
        }
        a.run()
        a.checkbox[0].check().run()
        self.submit("Save attendance")
        self.assertFalse(any(b.label == "Save attendance" for b in a.button))
        self.submit("Sign out")
        self.login(self.student)
        a.radio[0].set_value("History").run()
        self.assertEqual(a.dataframe[0].value["Status"].tolist(), ["Present"])

    def test_no_mail_student_flow(self):
        a = self.app
        self.login(self.owner)
        for box, value in zip(a.text_input, ["Python", "PY", "A"]):
            box.set_value(value)
        self.submit("Create subject")
        s = self.store.subjects("teacher")[0]
        self.submit("Sign out")
        self.auth.reset_mock()
        a.query_params["join_code"] = s["invite"]
        a.run()
        self.assertEqual(a.radio[0].value, "New student")
        self.assertEqual(a.text_input[0].value, s["invite"])
        a.text_input[1].set_value("Student One")
        a.text_input[2].set_value("cs-18")
        self.submit("Join class")
        code = a.code[0].value
        self.assertNotIn("session", a.session_state)
        self.submit("I saved my pass · Continue")
        self.assertFalse(a.code)
        self.assertNotIn("new_pass", a.session_state)
        self.assertNotIn(code, str(a.session_state["session"]))
        self.assertIn("CS-18", a.text[0].value)
        self.assertEqual(self.store.roster("teacher", s["id"]), [])
        self.assertTrue(any("approval" in i.value for i in a.info))
        self.submit("Sign out")
        self.auth.sign_in_with_password.assert_not_called()
        self.signup.assert_not_called()

        self.login(self.owner)
        a.radio[0].set_value("Classes").run()
        self.assertTrue(any("CS-18" in x.value for x in a.caption))
        self.submit("Approve")
        a.radio[0].set_value("Attendance").run()
        self.submit("Review attendance")
        self.assertNotIn(code, str(a.dataframe[0].value))
        a.session_state[a.dataframe[0].key] = {
            "edited_rows": {"0": {"Status": "Present"}},
            "added_rows": [],
            "deleted_rows": [],
        }
        a.run()
        a.checkbox[0].check().run()
        self.submit("Save attendance")
        self.assertEqual(len(self.store.records("teacher", s["id"])), 1)
        self.submit("Sign out")
        self.auth.reset_mock()
        a.text_input[0].set_value(s["invite"])
        self.submit("Sign in")
        self.assertTrue(a.warning)
        self.assertNotIn("session", a.session_state)
        a.text_input[0].set_value(code)
        self.submit("Sign in")
        a.radio[0].set_value("History").run()
        self.assertEqual(a.dataframe[0].value["Status"].tolist(), ["Present"])
        self.auth.sign_in_with_password.assert_not_called()
        self.signup.assert_not_called()

    def test_cannot_register_student_as_teacher(self):
        a = self.app
        a.radio[0].set_value("Teacher sign in").run()
        a.checkbox[0].check().run()
        for field, value in zip(
            a.text_input, ["Name", self.student, "mock credential"]
        ):
            field.set_value(value)
        self.submit("Create account")
        self.assertTrue(a.warning)
        self.signup.assert_not_called()
        self.assertNotIn("session", a.session_state)

    def test_enrollment_after_store_code_reload(self):
        """The same database settings must not pin a previous Store implementation."""
        a = self.app
        self.store.register("teacher", self.owner, "Teacher", "teacher")
        sid = self.store.create_subject("teacher", "Test", "CS", "A")
        invite = self.store.subjects("teacher")[0]["invite"]
        from unittest.mock import Mock

        updated = Mock(wraps=self.store)
        with patch("src.database.db.Store", return_value=updated):
            a.radio[0].set_value("New student").run()
            for field, value in zip(a.text_input, [invite, "Example", "101"]):
                field.set_value(value)
            self.submit("Join class")
            updated.lock_invite.assert_called_once()
            self.assertEqual(len(self.store.roster("teacher", sid, 0)), 1)
            self.assertIn("new_pass", a.session_state)

    def test_student_reset_ui(self):
        from src.database import student_pass

        cfg = Settings(demo=False)
        db = self.store
        db.register("teacher", self.owner, "Teacher", "teacher")
        sid = db.create_subject("teacher", "Test", "CS", "A")
        invite = db.subjects("teacher")[0]["invite"]
        old = student_pass.enroll(cfg, db, invite, "Example", "7")
        uid = student_pass.sign_in(cfg, db, old)[0]["id"]
        db.membership("teacher", sid, uid, "approve")
        student = self.app
        self.submit("Forgot student pass?")
        student.text_input[0].set_value(invite)
        student.text_input[1].set_value("7")
        self.submit("Request new pass")
        self.submit("Check approval")
        self.assertEqual(len(student.code[0].value), 10)
        self.app = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=15
        ).run()
        self.login(self.owner)
        self.app.radio[0].set_value("Classes").run()
        self.submit("Refresh requests")
        self.assertTrue(
            next(b for b in self.app.button if b.label == "Approve reset").disabled
        )
        self.app.checkbox[0].check().run()
        self.submit("Approve reset")
        self.app = student
        self.submit("Check approval")
        self.assertNotEqual(student.code[0].value, old)
        self.submit("I saved my pass · Continue")
        self.assertEqual(student.session_state.session["uid"], uid)

    def test_student_checkin_ui(self):
        from src.database import student_pass

        cfg = Settings(demo=False)
        db = self.store
        db.register("teacher", self.owner, "Teacher", "teacher")
        sid = db.create_subject("teacher", "Test", "CS", "A")
        invite = db.subjects("teacher")[0]["invite"]
        private = student_pass.enroll(cfg, db, invite, "Example", "7")
        uid = student_pass.sign_in(cfg, db, private)[0]["id"]
        db.membership("teacher", sid, uid, "approve")
        teacher = self.app
        self.login(self.owner)
        self.app = student = AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=15
        ).run()
        student.text_input[0].set_value(private)
        self.submit("Sign in")
        self.assertFalse(student.code)
        self.assertTrue(
            next(b for b in student.button if b.label == "Mark myself present").disabled
        )
        self.app = teacher
        self.submit("Open check-in")
        code = teacher.code[0].value
        self.assertEqual(len(code), 8)
        self.app = student
        self.submit("Refresh classes")
        self.assertTrue(any("Check-in open" in i.value for i in student.info))
        student.text_input[0].set_value(code.lower())
        self.submit("Mark myself present")
        self.assertIn("Checked in", student.success[0].value)
        self.assertFalse(db.history(uid))
        self.assertTrue(
            next(b for b in student.button if b.label == "Mark myself present").disabled
        )
        self.app = teacher
        self.submit("Close check-in")
        self.submit("Review attendance")
        self.assertEqual(teacher.dataframe[0].value["Status"].tolist(), ["Present"])
        teacher.checkbox[0].check().run()
        self.submit("Save attendance")
        student.radio[0].set_value("History").run()
        self.assertEqual(student.dataframe[0].value["Status"].tolist(), ["Present"])

    def test_smart_capture_and_face_login_controls(self):
        from src.database import student_pass
        from src.pipelines.logic import sample_vectors

        db = self.store
        cfg = Settings(
            demo=False, biometrics=True, dsn="test-school", teachers=(self.owner,)
        )
        db.register("teacher", self.owner, "Teacher", "teacher")
        sid = db.create_subject("teacher", "Test", "CS", "A")
        code = db.subjects("teacher")[0]["invite"]
        private = student_pass.enroll(cfg, db, code, "Test", "7")
        uid = student_pass.sign_in(cfg, db, private)[0]["id"]
        db.membership("teacher", sid, uid, "approve")
        db.update_templates(uid, face=sample_vectors(0.1), voice=[0.1] * 256)
        with patch("src.database.config.read_config", return_value=cfg):
            a = self.app.run()
            a.radio[0].set_value("Face sign in").run()
            self.assertFalse(a.exception or a.error)
            self.assertNotIn("session", a.session_state)
            a.radio[0].set_value("Student sign in").run()
            a.text_input[0].set_value(private)
            self.submit("Sign in")
            a.radio[0].set_value("Recognition settings").run()
            self.assertTrue(
                next(b for b in a.button if b.label == "Link this browser").disabled
            )
            a.checkbox[0].check().run()
            with patch("src.screens.face_signin.browser_link", return_value="linked"):
                self.submit("Link this browser")
            self.assertTrue(db.get("SELECT 1 FROM face_devices WHERE student=?", uid))
            self.submit("Sign out")
            self.login(self.owner)
            for method in ["Classroom photo", "Voice attendance", "Photo + voice"]:
                next(r for r in a.radio if r.label == "Attendance method").set_value(
                    method
                ).run()
                next(c for c in a.checkbox if "permission" in c.label).check().run()
                self.assertFalse(a.exception or a.error)
                self.assertTrue(
                    next(b for b in a.button if b.label == "Review attendance").disabled
                )
                self.assertEqual(
                    bool(a.get("camera_input")), method != "Voice attendance"
                )
                self.assertEqual(
                    bool(a.get("audio_input")), method != "Classroom photo"
                )
