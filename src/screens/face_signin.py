"""The browser keeps a random device credential. No pass or face data goes into storage."""

import time
import streamlit as st

from src.database import face_signin
from src.database.db import Conflict
from src.database.student_pass import is_pass_student
from src.ui.base_layout import flash

_DEVICE_JS = """
export default function({data, setStateValue, parentElement}) {
    const marker = parentElement.querySelector("span");
    if (marker.dataset.loaded) return;
    marker.dataset.loaded = "true";
    try {
        const key = "nexa.face.device.v1";
        if (!window.isSecureContext) throw Error("HTTPS required");
        if (data.install) {
            localStorage.setItem(key, data.install);
            if (localStorage.getItem(key) !== data.install) throw Error("Storage unavailable");
            setStateValue("result", "linked");
        } else {
            setStateValue("result", localStorage.getItem(key) || "missing");
        }
    } catch {
        setStateValue("result", "blocked");
    }
}
"""
_device = st.components.v2.component(
    "nexa_face_device", html="<span hidden></span>", js=_DEVICE_JS
)


def browser_link(install=None):
    result = _device(
        data={"install": install},
        key="save_face_link" if install else "read_face_link",
        default={"result": ""},
        on_result_change=lambda: None,
    )
    return result.result


def sign_in(cfg, db, login):
    st.subheader("Face sign in")
    link = browser_link()
    if not link:
        st.caption(
            "Checking this browser. If it cannot access storage, choose Student sign in."
        )
        return
    if link in ("blocked", "missing"):
        st.info(
            "First sign in with your private pass. Open Recognition settings, save your face sample and link this browser on your personal device."
        )
        if link == "blocked":
            st.warning(
                "Browser storage is unavailable here. Use a normal browser window with site storage enabled."
            )
        return
    st.caption(
        "Look at the camera alone in even light. Only the profile linked to this browser will be checked."
    )
    shot = st.camera_input("Take a fresh photo", key="face_signin_shot")
    if st.button(
        "Sign in with face", type="primary", width="stretch", disabled=shot is None
    ):
        try:
            with st.spinner("Verifying your face…"):
                result = face_signin.sign_in(cfg, db, link, shot.getvalue())
        except PermissionError:
            st.warning(
                "Could not verify this face or browser. Retake the photo or use Student sign in. After three failed attempts, link your browser again."
            )
        else:
            login(*result)


def device_settings(cfg, db, account, has_photo, approved):
    if not is_pass_student(account):
        return
    uid = account["id"]
    st.subheader("Face sign in")
    if token := st.session_state.get("pending_face_link"):
        result = browser_link(token)
        if result == "linked":
            del st.session_state.pending_face_link
            flash(
                "Browser linked. Next time choose Face sign in and take a fresh photo."
            )
        if result == "blocked" or st.button("Cancel linking"):
            del st.session_state.pending_face_link
            face_signin.unlink(db, uid)
            st.warning("Browser link cancelled. Use your private pass to sign in.")
        else:
            st.caption("Saving the link in this browser…")
        return
    device = db.get(
        "SELECT failures FROM face_devices WHERE student=? AND expires_at>?",
        uid,
        int(time.time()),
    )
    if device:
        st.caption(
            "Face sign in locked after three attempts."
            if device["failures"] >= 3
            else "One browser linked. Linking another browser replaces it."
        )
        if st.button("Disable face sign in"):
            face_signin.unlink(db, uid)
            flash("Face sign in disabled. Your class attendance profile is unchanged.")
    if not has_photo or not approved:
        st.caption(
            "Save a face sample and get approved in at least one class to enable face sign in."
        )
        return
    st.caption(
        "Use only a personal device. The link lasts 30 days. A camera check cannot reliably detect printed photos or replays. Keep your private pass for recovery."
    )
    ready = st.checkbox(
        "This is my private browser. I want to sign in here with my face."
    )
    if st.button("Link this browser", disabled=not ready):
        try:
            token = face_signin.link(cfg, db, st.session_state.session["access"])
        except (PermissionError, Conflict):
            st.warning(
                "Sign in with your private pass and check your class approval first."
            )
            return
        st.session_state.pending_face_link = token
        st.rerun()
