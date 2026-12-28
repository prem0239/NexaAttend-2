"""NexaAttend 2 • Prem Bhoi"""

import streamlit as st
from src.database.config import read_config
from src.database.db import Store, Conflict
from src.database.auth import demo_store, check_session
from src.screens.home_screen import home_screen
from src.screens.student_screen import student_screen
from src.screens.teacher_screen import teacher_screen
from src.ui.base_layout import theme, banner, logout


@st.cache_resource(show_spinner=False, ttl=300)
def schema_ready(dsn):
    # Cache only the check. A cached Store would retain old methods after
    # Streamlit reloads the database module during an in-place deployment.
    Store(dsn).check_schema()
    return True


def main():
    st.set_page_config(
        page_title="NexaAttend · Attendance",
        page_icon=":material/fact_check:",
        layout="wide",
    )
    theme()
    try:
        cfg = read_config()
        if cfg.demo:
            if "demo_db" not in st.session_state:
                st.session_state.demo_db = demo_store()
            db = st.session_state.demo_db
        else:
            schema_ready(cfg.dsn)
            db = Store(cfg.dsn)
    except Exception as exc:
        print("School configuration failed.", type(exc).__name__)
        banner()
        st.error(
            "School mode could not start. Check the authentication and database settings, then reload."
        )
        return
    session = st.session_state.get("session")
    account = check_session(cfg, db, session)
    if session and account is None:
        logout()
    left, right = st.columns([3, 2], vertical_alignment="center")
    with left:
        banner()
    with right:
        if account:
            if st.button(
                "Switch workspace" if cfg.demo else "Sign out",
                icon=":material/logout:",
                width="stretch",
            ):
                logout()
    if account and cfg.demo:
        st.caption(
            "DEMO   /   Fictional data only   ·   Refreshing the page resets this workspace."
        )
    if notice := st.session_state.pop("notice", None):
        st.success(notice)
    if not account:
        home_screen(cfg, db)
    elif account["role"] == "student":
        student_screen(cfg, db, account)
    elif account["role"] == "teacher":
        teacher_screen(cfg, db, account)
    st.divider()
    st.caption("NexaAttend 2.0   ·   Designed and built by Prem Bhoi")


if __name__ == "__main__":
    try:
        main()
    except Conflict as error:
        st.warning(str(error))
    except Exception as exc:
        print("NexaAttend could not finish a request.", type(exc).__name__)
        st.error(
            "The request could not be completed. Check your connection and the saved records before trying again."
        )
