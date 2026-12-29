from datetime import datetime
import time
import streamlit as st
from src.database import checkins
from src.database.db import Conflict
from src.ui.base_layout import flash


def show_window(db, teacher, sid, day, period, enrolled):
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
            a, b = st.columns(2)
            a.button("Refresh check-ins", icon=":material/refresh:", width="stretch")
            if b.button(
                "Close check-in", width="stretch", key=f"close_{sid}_{day}_{period}"
            ):
                checkins.close_for_review(db, teacher, sid, day, period)
                flash(
                    "Check-in closed. Review the submissions before saving attendance."
                )
        else:
            st.caption(
                "Optional. Share a five-minute code with students in the room. You confirm the final marks."
            )
            if st.button("Open check-in"):
                checkins.open_window(db, teacher, sid, day, period)
                st.rerun()
        if current:
            count = current["total"]
            st.progress(
                min(1.0, count / max(1, enrolled)),
                text=f"{count} of {enrolled} checked in",
            )
            st.caption(
                "Review attendance closes check-in. Reopening keeps existing submissions."
            )


def student_form(db, uid, sid, windows):
    has_open = False
    for row in windows:
        period = row["period"]
        if row["submitted"]:
            st.success(f"Period {period} · Checked in. Waiting for teacher review.")
        elif row["expires_at"] > time.time():
            end = datetime.fromtimestamp(row["expires_at"], checkins.IST).strftime(
                "%I:%M:%S %p"
            )
            st.info(f"Period {period} · Check-in open until {end} IST")
            has_open = True
    if not has_open:
        if not windows:
            st.caption(
                "No open check-in. Choose Refresh classes when your teacher shares the attendance code."
            )
        st.button(
            "Mark myself present", key="closed_" + sid, disabled=True, width="stretch"
        )
        return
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
