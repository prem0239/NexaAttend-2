from src.screens import face_signin
from src.screens.pass_recovery import student_request
import time

import streamlit as st
from supabase_auth.errors import AuthError

from src.database import student_pass
from src.database.auth import authenticate, client, confirm_face
from src.database.db import Conflict
from src.pipelines.face_pipeline import one_face
from src.screens.password_reset import forgot_password, show_recovery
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
        "Sign in with your face or pass, join a class or open the teacher register."
        if cfg.biometrics
        else "Join a class, check your attendance or open the teacher register.",
    )
    if show_recovery(cfg):
        return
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
    if "pass_request" in st.session_state:
        return student_request(db)
    if "new_pass" in st.session_state:
        st.success(
            "Pass replaced. Save your new pass now. Your attendance is unchanged."
            if st.session_state.get("replaced_pass")
            else "Your request is with your teacher. Save your student pass now."
        )
        st.caption(
            "Copy this pass to your password manager. You’ll need it each time you sign in. "
            "It is shown only once. Keep it private, even from your teacher."
        )
        st.code(st.session_state.new_pass, language=None)
        if st.button("I saved my pass · Continue", type="primary", width="stretch"):
            st.session_state.pop("replaced_pass", None)
            code = st.session_state.pop("new_pass")
            finish_login(*student_pass.sign_in(cfg, db, code))
        return
    invite = st.query_params.get("join_code", "")[:32]
    view = st.radio(
        "Account",
        ["Student sign in", "New student", "Teacher sign in"]
        + (["Face sign in"] if cfg.biometrics else []),
        index=1 if invite else 0,
        key="portal_join" if invite else "portal",
        horizontal=True,
        label_visibility="collapsed",
    )
    if view == "Face sign in":
        face_signin.sign_in(cfg, db, login)
    elif view == "New student":
        with st.form("student_enrollment"):
            st.caption("Already have a pass? Sign in and use Join a class instead.")
            join_code = st.text_input("Class code", value=invite, max_chars=32)
            a, b = st.columns([2, 1])
            name = a.text_input("Full name", max_chars=80)
            roll = b.text_input("Roll number", max_chars=24)
            submit = st.form_submit_button(
                "Join class", type="primary", width="stretch"
            )
        if submit:
            try:
                st.session_state.new_pass = student_pass.enroll(
                    cfg, db, join_code, name, roll
                )
            except Conflict as exc:
                st.warning(str(exc))
                return
            st.query_params.clear()
            st.rerun()
    elif view == "Student sign in":
        with st.form("student_access", clear_on_submit=True):
            code = st.text_input(
                "Private student pass",
                type="password",
                max_chars=64,
                help="Paste the pass you saved when you joined your first class.",
            )
            submit = st.form_submit_button("Sign in", type="primary", width="stretch")
        if st.button("Forgot student pass?"):
            st.session_state.pass_request = None
            st.rerun()
        if submit:
            try:
                result = student_pass.sign_in(cfg, db, code)
            except PermissionError:
                st.warning(
                    "Check your private pass. Use New student if you only have a class code."
                )
                return
            finish_login(*result)
        st.caption(
            "First visit? Select New student. To check in, open My classes after signing in. Choose Refresh classes to see open periods."
        )
    else:
        email_login(cfg, db)


def finish_login(account, token, until):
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


def email_login(cfg, db):
    st.caption(
        "Use your NexaAttend password. Register only if this is your first visit."
    )
    if st.session_state.pop("registration_submitted", False):
        st.session_state.teacher_signup = False
        st.info(
            "New account? Check your inbox and spam for the confirmation link. "
            "Already registered? Sign in or use Forgot password. Registering again does not change your password."
        )
    signup = st.checkbox("Register an approved teacher email", key="teacher_signup")
    view = "Create account" if signup else "Sign in"
    with st.form(f"credentials_{view}", clear_on_submit=True):
        if signup:
            name = st.text_input("Full name", max_chars=80)
        email = st.text_input("Email", max_chars=254).strip()
        password = st.text_input(
            "Password",
            type="password",
            autocomplete="new-password" if signup else "current-password",
        )
        submit = st.form_submit_button(view, type="primary", width="stretch")
    if not signup:
        forgot_password()
    if submit:
        if not email or not password:
            st.warning("Enter an email and password.")
            return
        if signup:
            if email.lower() not in cfg.teachers:
                st.warning(
                    "Only approved teachers can register here. Students can select New student."
                )
                return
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
            except (AuthError, ValueError, PermissionError) as exc:
                code = getattr(exc, "code", None)
                if code in ("user_already_exists", "email_exists"):
                    st.session_state.registration_submitted = True
                    st.rerun()
                if code in ("over_email_send_rate_limit", "over_request_rate_limit"):
                    st.warning(
                        "Too many requests. Check your inbox for an existing link or try again later."
                    )
                elif code == "email_address_not_authorized":
                    st.error(
                        "The school's email service cannot send to this address yet. Ask your teacher to check email delivery."
                    )
                else:
                    st.error(
                        "Registration could not be completed. Check your email or contact your administrator."
                    )
                return
            st.session_state.registration_submitted = True
            st.rerun()
        else:
            try:
                account, token, until = authenticate(cfg, db, email, password)
            except (AuthError, ValueError, PermissionError) as exc:
                code = getattr(exc, "code", None)
                if code == "invalid_credentials" or (
                    isinstance(exc, AuthError)
                    and not code
                    and getattr(exc, "status", None) == 400
                ):
                    st.error(
                        "Email or password did not match. Use Forgot password to reset your NexaAttend password."
                    )
                elif code == "email_not_confirmed":
                    st.warning(
                        "Confirm your teacher email first. Check your inbox and spam for the confirmation link."
                    )
                elif code == "over_request_rate_limit":
                    st.warning("Too many sign-in attempts. Please try again later.")
                elif isinstance(exc, PermissionError):
                    st.error(
                        "Unable to verify the profile. Ask your administrator to check the account and role."
                    )
                else:
                    st.error(
                        "Could not open your workspace. Please try again later or contact your administrator."
                    )
                return
            finish_login(account, token, until)
