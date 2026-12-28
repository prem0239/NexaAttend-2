import time
import streamlit as st
from src.database import pass_recovery as recovery
from src.database.db import Conflict
from src.ui.base_layout import flash


def student_request(db):
    st.subheader("Forgot student pass?")
    ticket = st.session_state.pass_request
    if ticket is None:
        with st.form("request_new_pass"):
            st.caption(
                "Use a class where your teacher has approved you. Have your teacher nearby to verify your identity within 15 minutes."
            )
            invite = st.text_input("Class code", max_chars=12)
            roll = st.text_input("Roll number", max_chars=24)
            if st.form_submit_button("Request new pass", type="primary"):
                try:
                    st.session_state.pass_request = recovery.request(db, invite, roll)
                    st.rerun()
                except Conflict as exc:
                    st.warning(str(exc))
    elif ticket.expires <= time.time():
        st.warning(
            "This reference expired. Return to sign in and request another pass."
        )
    else:
        st.write("Show this reference to your teacher in person.")
        st.code(ticket.reference, language=None)
        st.info(
            "Keep this tab open. Do not reload. If your class and roll match an approved account, your teacher can approve this reference within 15 minutes."
        )
        if st.button("Check approval", type="primary"):
            try:
                code = recovery.claim(db, ticket)
            except Conflict as exc:
                st.warning(str(exc))
            else:
                if code:
                    del st.session_state.pass_request
                    st.session_state.new_pass = code
                    st.session_state.replaced_pass = True
                    st.rerun()
                st.caption(
                    "No approval yet. If your teacher cannot see the reference, check your details and try again in 15 minutes."
                )
    if st.button("Back to sign in"):
        if ticket is not None:
            recovery.cancel(db, ticket)
        del st.session_state.pass_request
        st.rerun()


def teacher_requests(db, uid, sid):
    st.subheader("Student pass recovery")
    st.button("Refresh requests")
    rows = recovery.pending(db, uid, sid)
    if not rows:
        st.caption("No active pass requests for this class.")
        return
    st.warning(
        "Approval immediately replaces the pass for every class. Verify identity in person and match the reference on the student’s screen. Never ask for a private pass."
    )
    for row in rows:
        ref = row["id"]
        with st.container(border=True):
            st.text(row["name"] + " · Roll " + row["email"].split(" · ")[0])
            st.write("Recovery reference")
            st.code(ref, language=None)
            verified = st.checkbox(
                "I verified the student and matched this reference in person.",
                key="verify_" + ref,
            )
            a, b = st.columns(2)
            approve = a.button(
                "Approve reset", key="approve_" + ref, disabled=not verified
            )
            reject = b.button("Reject reset", key="reject_" + ref)
            if (approve and verified) or reject:
                recovery.decide(db, uid, sid, ref, approve and verified)
                flash(
                    "Approved. Ask the student to choose Check approval in the same tab."
                    if approve
                    else "Request declined."
                )
