"""Exercise the installed Supabase SDK with generated responses and no network."""

import os
import time
from unittest import TestCase
from unittest.mock import patch
import httpx
from src.database.auth import authenticate, check_session
from src.database.config import Settings
from src.database.db import Store


class SupabaseResponses(TestCase):
    def test_confirmed_identity_refresh(self):
        cfg = Settings(
            demo=False,
            url="https://example.supabase.co",
            public_key="sb_publishable_sample",
            teachers=("teacher@example.invalid",),
        )
        store = Store()
        user = {
            "id": "12345678-1234-1234-1234-123456789012",
            "aud": "authenticated",
            "role": "authenticated",
            "email": "teacher@example.invalid",
            "app_metadata": {},
            "user_metadata": {"display_name": "Demo Teacher"},
            "created_at": "2026-01-01T01:02:03Z",
            "email_confirmed_at": "2026-01-01T01:02:03Z",
        }
        response = {
            "access_token": "mock_access",
            "token_type": "bearer",
            "expires_in": 3600,
            "refresh_token": "mock_refresh",
            "user": user,
        }

        def send(client, req, *args, **kwargs):
            self.assertEqual(req.url.host, "example.supabase.co")
            self.assertEqual(req.headers["apikey"], cfg.public_key)
            if req.url.path.endswith("/token"):
                return httpx.Response(200, json=response, request=req)
            if req.url.path.endswith("/user"):
                self.assertEqual(req.headers["Authorization"], "Bearer mock_access")
                return httpx.Response(200, json=user, request=req)
            self.fail("Unexpected request from Supabase client")

        # No connection is opened. Ignore local proxy config for the test client.
        with (
            patch.object(httpx.Client, "send", send),
            patch.dict(os.environ, {}, clear=True),
        ):
            row, token, until = authenticate(cfg, store, user["email"], "simulated")
            self.assertEqual(row["role"], "teacher")
            self.assertLess(time.time(), until)
            self.assertLessEqual(until, time.time() + 2700)
            session = {
                "uid": row["id"],
                "role": "teacher",
                "until": until,
                "access": token,
            }
            self.assertEqual(check_session(cfg, store, session)["id"], row["id"])
            user["email"] = "student@example.invalid"
            session["checked"] = 0
            self.assertIsNone(check_session(cfg, store, session))
