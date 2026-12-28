"""Password reset screens. A reset never creates a NexaAttend login session."""

import streamlit as st
from supabase_auth.errors import AuthError

from src.database import recovery


def _return_to_login(message=None):
    st.session_state.pop("password_change", None)
    st.session_state.pop("request_reset", None)
    st.session_state.portal = "Teacher sign in"
    st.session_state.teacher_signup = False
    if message:
        st.session_state.notice = message
    st.rerun()


def _request(cfg):
    st.subheader("Reset your NexaAttend password")
    st.caption(
        "Enter your approved teacher email. Your classes and attendance will stay the same."
    )
    with st.form("request_password_reset", clear_on_submit=True):
        email = st.text_input("Teacher email", max_chars=254).strip().lower()
        submit = st.form_submit_button(
            "Send reset email", type="primary", width="stretch"
        )
    if submit:
        if not email or "@" not in email:
            st.warning("Enter your teacher email address.")
        else:
            try:
                recovery.request_reset(cfg, email)
            except (AuthError, ValueError, PermissionError) as exc:
                if getattr(exc, "code", None) in (
                    "over_email_send_rate_limit",
                    "over_request_rate_limit",
                ):
                    st.warning(
                        "Email limit reached. Check your inbox and spam for the latest reset email before trying again later."
                    )
                else:
                    st.error("Could not request a reset email. Please try again later.")
            else:
                _return_to_login(
                    "If this is a registered teacher address, check your inbox and spam for Reset Password. "
                    "Open the latest email within 15 minutes. Keep the link private."
                )
    if st.button("Back to sign in", width="stretch"):
        _return_to_login()


def _change(cfg):
    state, code = st.session_state.password_change
    if not code or not recovery.pending(cfg, state):
        st.warning(
            "This reset link is invalid or expired. Request a new one from Teacher sign in."
        )
    else:
        st.subheader("Set a new NexaAttend password")
        st.caption("Use 12 or more characters. Choose a unique password for this app.")
        with st.form("choose_password", clear_on_submit=True):
            password = st.text_input(
                "New password", type="password", autocomplete="new-password"
            )
            repeat = st.text_input(
                "Confirm new password", type="password", autocomplete="new-password"
            )
            submitted = st.form_submit_button(
                "Save new password", type="primary", width="stretch"
            )
        if submitted:
            if len(password) < 12 or not password.strip():
                st.warning("Use at least 12 characters.")
            elif password != repeat:
                st.warning("The passwords do not match. Please enter them again.")
            else:
                try:
                    recovery.change_password(cfg, state, code, password)
                except (AuthError, ValueError, PermissionError) as exc:
                    if getattr(exc, "code", None) in ("weak_password", "same_password"):
                        st.warning(
                            "Choose a stronger, different password. Request a fresh link to try again."
                        )
                    else:
                        st.error(
                            "Password change could not be confirmed. Request a new link and use the latest email."
                        )
                else:
                    _return_to_login(
                        "Password changed. Sign in with your new NexaAttend password."
                    )
    if st.button("Back to sign in", width="stretch"):
        _return_to_login()


def show_recovery(cfg):
    """Handle the callback in the tab that opened the email, before portal selection."""
    if "reset" in st.query_params:
        params = st.query_params
        state, code = params.get("reset", ""), params.get("code", "")
        # Discard URL parameters immediately. Never render or log the code.
        if (
            len(state) != 32
            or len(code) > 512
            or len(params.get_all("code")) != 1
            or len(params.get_all("reset")) != 1
        ):
            state, code = "", ""
        st.session_state.password_change = (state, code)
        st.query_params.clear()
        st.rerun()
    if "password_change" in st.session_state:
        _change(cfg)
        return True
    if st.session_state.get("request_reset"):
        _request(cfg)
        return True
    return False


def forgot_password():
    if st.button("Forgot password?", key="forgot_password", type="tertiary"):
        st.session_state.request_reset = True
        st.rerun()
