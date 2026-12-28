"""Isolated response tests. No messages or private credentials leave the process."""

import json
import os
from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from streamlit import cache_resource
from streamlit.testing.v1 import AppTest

from src.database import recovery
from src.database.config import Settings
from src.database.db import Store


class Recovery(TestCase):
    def setUp(self):
        self.cfg = Settings(
            url="https://example.supabase.co",
            public_key="sb_publishable_test",
            dsn="test-recovery",
            public_url="https://app.example.invalid",
            teachers=("teacher@example.invalid",),
            demo=False,
        )
        self.owner = self.cfg.teachers[0]
        self.user = {
            "id": "abffaaaa-2222-2222-aaaa-222222222222",
            "email": self.owner,
            "aud": "authenticated",
            "role": "authenticated",
            "created_at": "2026-01-01T01:02:03Z",
            "email_confirmed_at": "2026-01-01T01:02:03Z",
            "user_metadata": {"display_name": "Teacher"},
            "app_metadata": {},
        }
        self.store = Store()
        self.sent = []
        self.fail_mail = False
        self.bad_login = False
        self.state = ""
        cache_resource.clear()
        self.addCleanup(cache_resource.clear)
        for context in (
            patch.dict(os.environ, {}, clear=True),
            patch.dict(recovery._requests, {}, clear=True),
            patch("src.database.config.read_config", return_value=self.cfg),
            patch("src.database.db.Store", return_value=self.store),
            patch.object(
                httpx.Client, "send", lambda client, req, **kw: self.transport(req)
            ),
        ):
            context.start()
            self.addCleanup(context.stop)

    def transport(self, req):
        self.assertEqual(req.url.host, "example.supabase.co")
        action = req.url.path.split("/")[-1]
        self.sent.append(action)
        body = json.loads(req.content or b"{}")
        status = 200
        data = {}
        if action == "recover":
            self.assertEqual(body["email"], self.owner)
            self.assertTrue(body["code_challenge"])
            self.assertEqual(body["code_challenge_method"], "s256")
            target = urlsplit(req.url.params["redirect_to"])
            self.assertEqual(target.netloc, "app.example.invalid")
            self.state = parse_qs(target.query)["reset"][0]
            if self.fail_mail:
                status, data = (
                    429,
                    {"code": "over_email_send_rate_limit", "message": "private"},
                )
        elif action == "token":
            if req.url.params["grant_type"] == "pkce":
                self.assertEqual(body["auth_code"], "example-code")
                self.assertTrue(body["code_verifier"])
            else:
                self.assertEqual(req.url.params["grant_type"], "password")
            data = {
                "user": self.user,
                "access_token": "simulated_access",
                "token_type": "bearer",
                "expires_in": 3600,
                "refresh_token": "simulated_refresh",
            }
            if self.bad_login:
                status, data = (
                    400,
                    {"code": "invalid_credentials", "message": "private"},
                )
        elif action == "user":
            self.assertEqual(req.method, "PUT")
            self.assertEqual(req.headers["Authorization"], "Bearer simulated_access")
            self.assertEqual(body, {"password": "synthetic password"})
            data = self.user
        elif action == "logout":
            self.assertEqual(req.url.params["scope"], "local")
        else:
            self.fail("Unexpected SDK operation")
        return httpx.Response(
            status,
            json=data,
            request=req,
            headers={"X-Supabase-Api-Version": "2024-01-01"},
        )

    def app(self):
        return AppTest.from_file(
            str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=15
        )

    def click(self, a, name):
        next(b for b in a.button if b.label == name).click().run()
        self.assertFalse(a.exception)

    def test_recovery_in_new_tab_then_existing_teacher_signin(self):
        uid = self.user["id"]
        self.store.register(uid, self.owner, "Teacher", "teacher")
        self.store.create_subject(uid, "Python", "CS", "A")
        a = self.app().run()
        a.radio[0].set_value("Teacher sign in").run()
        self.bad_login = True
        a.text_input[0].set_value(self.owner)
        a.text_input[1].set_value("wrong")
        self.click(a, "Sign in")
        self.assertIn("Forgot password", a.error[0].value)
        self.assertNotIn("private", a.error[0].value)
        self.bad_login = False
        self.click(a, "Forgot password?")
        a.text_input[0].set_value(self.owner.upper())
        self.click(a, "Send reset email")
        self.assertEqual(a.radio[0].value, "Teacher sign in")
        self.assertIn("inbox", a.success[0].value)
        self.assertNotIn("session", a.session_state)
        b = self.app()
        b.query_params.update({"reset": self.state, "code": "example-code"})
        b.run()
        self.assertFalse(b.query_params)
        self.assertEqual(
            [x.label for x in b.text_input], ["New password", "Confirm new password"]
        )
        b.text_input[0].set_value("synthetic password")
        b.text_input[1].set_value("doesn't match")
        self.click(b, "Save new password")
        self.assertTrue(b.warning)
        self.assertEqual(self.sent, ["token", "recover"])
        for field in b.text_input:
            field.set_value("synthetic password")
        self.click(b, "Save new password")
        self.assertEqual(self.sent, ["token", "recover", "token", "user", "logout"])
        self.assertNotIn("session", b.session_state)
        self.assertNotIn("password_change", b.session_state)
        self.assertEqual(b.radio[0].value, "Teacher sign in")
        self.assertIn("Password changed", b.success[0].value)
        b.text_input[0].set_value(self.owner)
        b.text_input[1].set_value("synthetic password")
        self.click(b, "Sign in")
        self.assertEqual(b.session_state["session"]["uid"], uid)
        self.assertEqual(len(self.store.subjects(uid)), 1)
        self.assertNotIn("session", a.session_state)
        with self.assertRaises(PermissionError):
            recovery.change_password(
                self.cfg, self.state, "example-code", "synthetic password"
            )
        self.assertEqual(self.sent.count("user"), 1)

    def test_change_never_runs_if_provider_rejects_callback(self):
        recovery.request_reset(self.cfg, self.owner)
        self.bad_login = True
        a = self.app()
        a.query_params.update({"reset": self.state, "code": "example-code"})
        a.run()
        for field in a.text_input:
            field.set_value("synthetic password")
        self.click(a, "Save new password")
        self.assertIn("could not be confirmed", a.error[0].value)
        self.assertNotIn("private", a.error[0].value)
        self.assertNotIn("session", a.session_state)
        self.assertEqual(self.sent, ["recover", "token"])

    def test_reset_does_not_allow_another_identity(self):
        recovery.request_reset(self.cfg, self.owner)
        self.user["email"] = "unrelated@example.invalid"
        with self.assertRaises(PermissionError):
            recovery.change_password(
                self.cfg, self.state, "example-code", "synthetic password"
            )
        self.assertEqual(self.sent, ["recover", "token", "logout"])

    def test_expired_or_removed_approval_fails_closed(self):
        recovery.request_reset(self.cfg, self.owner)
        self.assertFalse(recovery.pending(replace(self.cfg, teachers=()), self.state))
        with patch.object(recovery.time, "monotonic", return_value=10**15):
            self.assertFalse(recovery.pending(self.cfg, self.state))
        a = self.app()
        a.query_params.update({"reset": self.state, "code": "example-code"})
        a.run()
        self.assertFalse(a.text_input or a.query_params)
        self.assertIn("expired", a.warning[0].value)
        self.click(a, "Back to sign in")
        self.assertEqual(a.radio[0].value, "Teacher sign in")
        self.assertEqual(self.sent, ["recover"])

    def test_only_teachers_can_request_reset_and_demo_never_sends(self):
        recovery.request_reset(replace(self.cfg, demo=True), self.owner)
        recovery.request_reset(self.cfg, "student@example.invalid")
        self.assertFalse(self.sent)

    def test_rate_limit_shows_actionable_message_without_session(self):
        self.fail_mail = True
        a = self.app().run()
        a.radio[0].set_value("Teacher sign in").run()
        self.click(a, "Forgot password?")
        a.text_input[0].set_value(self.owner)
        self.click(a, "Send reset email")
        self.assertIn("limit", a.warning[0].value)
        self.assertNotIn("session", a.session_state)
        self.assertFalse(recovery.pending(self.cfg, self.state))

    def test_verified_signin_restores_only_missing_profile(self):
        a = self.app().run()
        a.radio[0].set_value("Teacher sign in").run()
        a.text_input[0].set_value(self.owner)
        a.text_input[1].set_value("synthetic password")
        self.click(a, "Sign in")
        self.assertEqual(self.store.person(self.user["id"])["role"], "teacher")
        self.assertTrue(any(b.label == "Create subject" for b in a.button))
        self.assertEqual(self.sent, ["token"])
