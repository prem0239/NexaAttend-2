"""Configuration tests only use fictional keys and local string parsing."""

import os
from unittest import TestCase
from unittest.mock import patch
from psycopg.conninfo import conninfo_to_dict
from src.database.config import read_config

SAMPLE = dict(
    NEXA_MODE="school",
    SUPABASE_URL="https://example.supabase.co",
    SUPABASE_PUBLISHABLE_KEY="sb_publishable_example",
    TEACHER_EMAILS=" Teacher@Example.invalid ",
    NEXA_DATABASE_URL="postgresql://nexa_app.example@region.pooler.supabase.com:5432/postgres",
    NEXA_DATABASE_PASSWORD="test /@?#%:' \\",
)


class Configuration(TestCase):
    def settings(self, values):
        with (
            patch.dict(os.environ, values, clear=True),
            patch("src.database.config.st.secrets", {}),
        ):
            return read_config()

    def test_private_password(self):
        cfg = self.settings(SAMPLE)
        self.assertFalse(cfg.demo or cfg.biometrics)
        self.assertEqual(cfg.teachers, ("teacher@example.invalid",))
        self.assertEqual(
            conninfo_to_dict(cfg.dsn)["password"], SAMPLE["NEXA_DATABASE_PASSWORD"]
        )
        self.assertNotIn("test /", repr(cfg))

    def test_invalid_database_configuration(self):
        for key, value in (
            (
                "NEXA_DATABASE_URL",
                SAMPLE["NEXA_DATABASE_URL"].replace("nexa_app", "postgres"),
            ),
            ("SUPABASE_URL", "https://different.supabase.co"),
            ("NEXA_DATABASE_PASSWORD", ""),
            ("SUPABASE_PUBLISHABLE_KEY", "sb_secret_forbidden"),
            ("NEXA_MODE", "demo"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.settings({**SAMPLE, key: value})
        with self.assertRaises(ValueError):
            self.settings({"NEXA_DATABASE_PASSWORD": "incomplete"})

    def test_embedded_password(self):
        sample = SAMPLE.copy()
        sample.pop("NEXA_DATABASE_PASSWORD")
        sample["NEXA_DATABASE_URL"] = sample["NEXA_DATABASE_URL"].replace(
            "@", ":testing%40example@"
        )
        cfg = self.settings(sample)
        self.assertEqual(conninfo_to_dict(cfg.dsn)["password"], "testing@example")
        with self.assertRaises(ValueError):
            self.settings({**sample, "NEXA_DATABASE_PASSWORD": "second"})
