"""Missing or partial school configuration must never unlock a shared demo."""

from dataclasses import dataclass
import os
from urllib.parse import urlsplit
import streamlit as st


@dataclass(frozen=True, repr=False)
class Settings:
    url: str = ""
    public_key: str = ""
    dsn: str = ""
    teachers: tuple = ()
    demo: bool = True
    face_radius: float = 0.46
    face_gap: float = 0.055
    verify_radius: float = 0.42
    voice_similarity: float = 0.78
    biometrics: bool = False
    public_url: str = ""


def read_config():
    try:
        config = dict(st.secrets)
    except FileNotFoundError:
        config = {}

    def get(name, default=""):
        return str(os.environ.get(name, config.get(name, default))).strip()

    keys = (
        "SUPABASE_URL",
        "SUPABASE_PUBLISHABLE_KEY",
        "NEXA_DATABASE_URL",
        "TEACHER_EMAILS",
    )
    values = [get(k) for k in keys]
    password = os.environ.get(
        "NEXA_DATABASE_PASSWORD", config.get("NEXA_DATABASE_PASSWORD")
    )
    configured = any(values) or password is not None
    mode = get("NEXA_MODE", "school" if configured else "demo")
    if mode == "demo" and not configured:
        return Settings()
    if (
        mode != "school"
        or not all(values)
        or not values[0].startswith("https://")
        or not values[2].startswith(("postgres://", "postgresql://"))
    ):
        raise ValueError("Incomplete school configuration")
    teachers = tuple(x.strip().lower() for x in values[3].split(",") if x.strip())
    if not teachers or not values[1].startswith("sb_publishable_"):
        raise ValueError("Invalid school configuration")
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db = conninfo_to_dict(values[2])
    user = db.get("user", "")
    if user.partition(".")[0] != "nexa_app" or not db.get("host"):
        raise ValueError("Use the restricted database role")
    auth_host = urlsplit(values[0]).hostname or ""
    if db["host"].endswith(".pooler.supabase.com") and auth_host.endswith(
        ".supabase.co"
    ):
        if user != "nexa_app." + auth_host.split(".")[0]:
            raise ValueError("Authentication and database projects do not match")
    if password is not None:
        if not isinstance(password, str) or not password or "password" in db:
            raise ValueError("Configure a single database password")
        values[2] = make_conninfo(values[2], password=password)
    elif not db.get("password"):
        raise ValueError("Missing database password")
    params = [
        float(get(k, d))
        for k, d in (
            ("FACE_DISTANCE", ".46"),
            ("FACE_MARGIN", ".055"),
            ("VERIFY_DISTANCE", ".42"),
            ("VOICE_SIMILARITY", ".78"),
        )
    ]
    if not all(0 < x < 1 for x in params):
        raise ValueError("Thresholds must be between zero and one")
    return Settings(
        *values[:3],
        teachers,
        False,
        *params,
        get("ENABLE_BIOMETRICS", "false").lower() == "true",
        get("APP_URL").rstrip("/"),
    )
