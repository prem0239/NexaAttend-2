import time
import streamlit as st
from src.database.auth import authenticate, client, confirm_face
from src.pipelines.face_pipeline import one_face
from src.ui.base_layout import hero


def login(account, access="", until=None, demo=False):
    st.session_state.pop("pending", None)
    st.session_state.session = {
        "uid": account["id"],
        "role": account["role"],
        "access": access,
        "until": until or time.time() + 3600,
        "demo": demo,
        "checked": time.time(),
    }
    st.rerun()


def home_screen(cfg, db):
    if cfg.demo:
        hero(
            "Interactive demo",
            "Take attendance and check your records",
            "Save a sample lecture as a teacher, then open a student’s history to see the result.",
        )
        a, b = st.columns(2, gap="medium")
        with a, st.container(border=True):
            st.subheader("Teacher")
            st.write(
                "Review photo and voice suggestions, take attendance and export records."
            )
            classes = {
                s["id"]: f"{s['name']} · {s['section']}"
                for s in db.subjects("demo-teacher")
            }
            start_subject = st.selectbox(
                "Sample class", list(classes), format_func=classes.get
            )
            if st.button(
                "Open teacher portal",
                type="primary",
                width="stretch",
                icon=":material/co_present:",
            ):
                st.session_state.subject = start_subject
                login(db.person("demo-teacher"), demo=True)
        with b, st.container(border=True):
            st.subheader("Student")
            st.write(
                "Check lecture history and attendance by subject as a sample student."
            )
            students = db.list(
                "SELECT id,name FROM people WHERE role='student' ORDER BY name"
            )
            choices = {s["id"]: s["name"] for s in students}
            uid = st.selectbox(
                "Sample student", options=list(choices), format_func=choices.get
            )
            if st.button(
                "Open student portal", width="stretch", icon=":material/school:"
            ):
                login(db.person(uid), demo=True)
        st.caption(
            "Fictional records stay in this session. Refreshing resets the demo. Camera and microphone access are off."
        )
        return
    hero(
        "Campus portal",
        "Welcome to NexaAttend",
        "Your verified account determines which workspace opens.",
    )
    pending = st.session_state.get("pending")
    if pending:
        if pending["expires"] < time.time() or pending["tries"] >= 3:
            del st.session_state.pending
            st.rerun()
        st.subheader("Confirm your identity")
        if not cfg.biometrics:
            st.error("Face checks are unavailable. Contact your school administrator.")
        else:
            image = st.camera_input("Take a clear photo with only your face in view")
            if st.button("Verify face", type="primary", disabled=image is None):
                pending["tries"] += 1
                try:
                    if confirm_face(
                        db,
                        pending["account"]["id"],
                        [one_face(image.getvalue())],
                        cfg.verify_radius,
                    ):
                        login(pending["account"], pending["access"], pending["until"])
                except Exception:
                    pass
                st.error(
                    "Could not confirm your identity. Retake the photo or contact your administrator."
                )
        if st.button("Cancel"):
            del st.session_state.pending
            st.rerun()
        return
    view = st.radio(
        "Account",
        ["Sign in", "Create account"],
        horizontal=True,
        label_visibility="collapsed",
    )
    with st.form("credentials", clear_on_submit=True):
        if view == "Create account":
            st.caption(
                "Use your school email and a password of at least 12 characters. Confirm your email before signing in."
            )
            name = st.text_input("Full name", max_chars=80)
        email = st.text_input("Email", max_chars=254).strip()
        password = st.text_input("Password", type="password")
        submit = st.form_submit_button(view, type="primary", width="stretch")
    if submit:
        if not email or not password:
            st.warning("Enter an email and password.")
            return
        if view == "Create account":
            if not name.strip() or len(password) < 12:
                st.warning(
                    "Enter a name and use at least 12 characters for your password."
                )
                return
            try:
                client(cfg).auth.sign_up(
                    {
                        "email": email,
                        "password": password,
                        "options": {
                            "data": {"display_name": name.strip()},
                            **(
                                {"email_redirect_to": cfg.public_url}
                                if cfg.public_url
                                else {}
                            ),
                        },
                    }
                )
                st.success(
                    "Check your email for a confirmation link, then return here to sign in."
                )
            except Exception:
                st.error(
                    "Registration could not be completed. Check your email or contact your administrator."
                )
        else:
            try:
                account, token, until = authenticate(cfg, db, email, password)
            except Exception:
                st.error(
                    "Sign in failed. Check your email, confirmation status and password."
                )
                return
            if account["face_gate"]:
                st.session_state.pending = dict(
                    account=account,
                    access=token,
                    until=until,
                    expires=time.time() + 180,
                    tries=0,
                )
                st.rerun()
            login(account, token, until)
