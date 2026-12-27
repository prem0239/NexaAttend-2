"""Missing or partial school configuration must never unlock a shared demo."""

from dataclasses import dataclass
import os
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
    mode = get("NEXA_MODE", "school" if any(values) else "demo")
    if mode == "demo" and not any(values):
        return Settings()
    if (
        mode != "school"
        or not all(values)
        or not values[0].startswith("https://")
        or not values[2].startswith(("postgres://", "postgresql://"))
    ):
        raise ValueError("Incomplete school configuration")
    teachers = tuple(x.strip().lower() for x in values[3].split(",") if x.strip())
    if not teachers or values[1].startswith("sb_secret_"):
        raise ValueError("Invalid school configuration")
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
