"""Teacher password recovery with Supabase PKCE. No admin key or app login.

The default Supabase email opens a new tab. Keep only the SDK's pre-login
verifier storage on the server, keyed by an opaque request ID. The callback
needs both that request and the one-use Supabase code. App restarts expire
pending requests. No password, access token or auth client goes in this map.
"""

import logging
import time
from dataclasses import dataclass
from secrets import token_urlsafe
from threading import Lock
from urllib.parse import urlsplit

from supabase_auth.errors import AuthError

from .auth import client


@dataclass(frozen=True, repr=False)
class _Pending:
    project: str
    email: str
    storage: object
    expires: float


_requests: dict[str, _Pending] = {}
_guard = Lock()
_LIFETIME = 15 * 60


def _prune():
    now = time.monotonic()
    for key in list(_requests):
        if _requests[key].expires <= now:
            del _requests[key]


def request_reset(cfg, email):
    """The user supplies only an address. Never accept a redirect from the UI."""
    email = email.strip().lower()
    if cfg.demo or email not in cfg.teachers:
        return
    url = urlsplit(cfg.public_url)
    if url.scheme != "https" or not url.hostname or url.query or url.fragment:
        raise ValueError("Set the school's APP_URL.")
    state = token_urlsafe(24)
    flow = client(cfg)
    flow.auth.reset_password_for_email(
        email, {"redirect_to": f"{cfg.public_url.rstrip('/')}/?reset={state}"}
    )
    with _guard:
        _prune()
        if len(_requests) >= 64:
            del _requests[next(iter(_requests))]
        _requests[state] = _Pending(
            cfg.url, email, flow.options.storage, time.monotonic() + _LIFETIME
        )


def pending(cfg, state):
    with _guard:
        _prune()
        attempt = _requests.get(state)
        return bool(
            attempt
            and attempt.project == cfg.url
            and attempt.email in cfg.teachers
            and not cfg.demo
        )


def change_password(cfg, state, code, password):
    """Only an email-verified, allowlisted recovery can update its own password."""
    if len(password) < 12 or not password.strip() or not code or len(code) > 512:
        raise ValueError("Invalid reset form.")
    with _guard:
        _prune()
        attempt = _requests.pop(state, None)
    if (
        not attempt
        or cfg.demo
        or cfg.url != attempt.project
        or attempt.email not in cfg.teachers
    ):
        raise PermissionError()
    auth = client(cfg, storage=attempt.storage).auth
    result = auth.exchange_code_for_session({"auth_code": code})
    if not result.session:
        raise PermissionError()
    try:
        user = result.user
        if (
            not user
            or not user.email_confirmed_at
            or (user.email or "").strip().lower() != attempt.email
            or result.session.user.id != user.id
        ):
            raise PermissionError()
        changed = auth.update_user({"password": password})
        if not changed.user or changed.user.id != user.id:
            raise PermissionError()
    finally:
        try:
            auth.sign_out({"scope": "local"})
        except AuthError:
            # Session persistence and refresh are off. Never log the exception or credentials.
            logging.getLogger(__name__).warning(
                "Could not revoke the short-lived recovery session."
            )
