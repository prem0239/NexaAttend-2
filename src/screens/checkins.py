from datetime import datetime
import time
import streamlit as st
from src.database import checkins
from src.database.db import Conflict
from src.ui.base_layout import flash


def show_window(db, teacher, sid, day, period):
    current = checkins.window(db, teacher, sid, day, period)
    with st.container(border=True):
        st.write("**Student check-in**")
        if current and current["expires_at"] > time.time():
            end = datetime.fromtimestamp(current["expires_at"], checkins.IST).strftime(
                "%I:%M:%S %p"
            )
            st.caption(
                f"Share this attendance code in class. Period {period} closes at {end} IST or when you start review."
            )
            st.code(current["code"], language=None)
            st.button("Refresh check-ins")
        else:
            st.caption(
                "Optional. Share a five-minute code with students in the room. You confirm the final marks."
            )
            if st.button("Open check-in"):
                checkins.open_window(db, teacher, sid, day, period)
                st.rerun()
        if current:
            st.write(f"Checked in · {current['total']}")
            st.caption(
                "Review attendance closes check-in. Reopening keeps existing submissions."
            )


def student_form(db, uid, sid, submitted):
    if submitted:
        st.caption(
            "Awaiting teacher review for period " + ", ".join(str(p) for p in submitted)
        )
    with st.form("checkin_" + sid, clear_on_submit=True):
        code = st.text_input(
            "Attendance code",
            max_chars=10,
            placeholder="8 characters from your teacher",
        )
        if st.form_submit_button(
            "Mark myself present", type="primary", width="stretch"
        ):
            try:
                period, added = checkins.submit(db, uid, sid, code)
            except Conflict as exc:
                st.warning(str(exc))
            else:
                status = "Checked in" if added else "Already checked in"
                flash(
                    f"{status} for period {period}. Your teacher will review and save attendance."
                )
