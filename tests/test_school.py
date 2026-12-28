"""Exercise the school UI with simulated Supabase responses and isolated storage."""

from pathlib import Path
from types import SimpleNamespace
import time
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
        a.radio[0].set_value("Create account").run()
        for box, value in zip(
            a.text_input, ["Example", self.student, "mock credential"]
        ):
            box.set_value(value)
        self.submit("Create account")
        self.assertEqual(
            self.signup.call_args.args[0]["options"]["email_redirect_to"], self.url
        )
        self.assertFalse(self.store.list("SELECT * FROM people"))
        self.assertNotIn("session", a.session_state)

        self.assertEqual(a.radio[0].value, "Sign in")
        self.assertIn("confirmation link", a.success[0].value)
        self.assertEqual([field.value for field in a.text_input], ["", ""])

    def test_email_errors_do_not_open_a_session(self):
        from supabase_auth.errors import AuthApiError

        a = self.app
        a.radio[0].set_value("Create account").run()
        for error, expected in (
            ("email_address_not_authorized", "check email delivery"),
            ("over_email_send_rate_limit", "try again later"),
        ):
            self.signup.side_effect = AuthApiError("private error details", 400, error)
            for field, value in zip(
                a.text_input, ["Example", self.student, "mock credential"]
            ):
                field.set_value(value)
            a.button[0].click().run()
            self.assertFalse(a.exception or a.success)
            self.assertNotIn("session", a.session_state)
            self.assertEqual(a.radio[0].value, "Create account")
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
