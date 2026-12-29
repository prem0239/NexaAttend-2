from src.database import checkins
from src.screens.checkins import student_form
import streamlit as st
from src.pipelines.face_pipeline import one_face
from src.database.student_pass import is_pass_student
from src.database.db import Conflict
from src.pipelines.voice_pipeline import get_voice_embedding
from src.ui.base_layout import hero, flash, subject_card


def student_screen(cfg, db, account):
    uid = account["id"]
    subjects = db.student_subjects(uid)
    logs = db.history(uid)
    present = sum(m["present"] for m in logs)
    percent = f"{present / len(logs):.0%}" if logs else "—"
    hero(
        "Student portal",
        account["name"],
        "Your attendance across all lectures on record.",
    )
    if is_pass_student(account):
        st.text("Roll number · Reference     " + account["email"])
        if any(not s["approved"] for s in subjects):
            st.info(
                "Show your teacher the reference above for approval. Keep your pass private."
            )
            if st.button("Check approval", icon=":material/refresh:"):
                st.rerun()
    a, b, c = st.columns(3)
    a.metric("Attendance", percent)
    b.metric("Attended", present)
    c.metric("Missed", len(logs) - present)
    tabs = ["My classes", "History", "Join a class"]
    if cfg.biometrics:
        tabs.append("Recognition settings")
    join = st.query_params.get("join_code", "")
    tab = st.radio(
        "Student navigation",
        tabs,
        horizontal=True,
        index=2 if join else 0,
        label_visibility="collapsed",
    )
    if tab == "My classes":
        if not subjects:
            st.info("Use your teacher’s join code to request your first class.")
        submitted = {}
        if not cfg.demo and any(s["approved"] for s in subjects):
            st.caption(
                "To mark yourself present, ask your teacher for today's five-minute attendance code. Use the code under your class below."
            )
            for item in db.list(
                "SELECT subject,period FROM student_checkins WHERE student=? AND day=? ORDER BY period",
                uid,
                checkins.today(),
            ):
                submitted.setdefault(item["subject"], []).append(item["period"])
        cols = st.columns(2)
        for i, s in enumerate(subjects):
            with cols[i % 2]:
                own = [m for m in logs if m["id"] == s["id"]]
                subject_card(s, sum(m["present"] for m in own), len(own))
                if not s["approved"]:
                    st.caption("Waiting for teacher approval")
                elif not cfg.demo:
                    student_form(db, uid, s["id"], submitted.get(s["id"], []))
                with st.expander("Membership · " + s["code"] + " · " + s["section"]):
                    st.caption(
                        "Leaving hides this class’s marks until you are approved again."
                        if is_pass_student(account)
                        else "Leaving keeps your previous marks. Rejoining requires approval."
                    )
                    if st.button(
                        "Leave class" if s["approved"] else "Cancel request",
                        key="leave_" + s["id"],
                    ):
                        db.membership(uid, s["id"], uid, "leave")
                        flash("Membership removed.")
    elif tab == "History":
        if not logs:
            st.info("Your attendance will appear here once a teacher saves a lecture.")
        else:
            names = {m["id"]: m["name"] + " · " + m["code"] for m in logs}
            filter_id = st.selectbox(
                "Filter by subject",
                [""] + list(names),
                format_func=lambda x: names.get(x, "All subjects"),
            )
            st.dataframe(
                [
                    {
                        "Date": m["day"],
                        "Period": m["period"],
                        "Subject": m["name"],
                        "Status": "Present" if m["present"] else "Absent",
                    }
                    for m in logs
                    if not filter_id or m["id"] == filter_id
                ],
                hide_index=True,
                width="stretch",
            )
    elif tab == "Join a class":
        with st.form("enroll"):
            invite = st.text_input("Class join code", value=join[:32], max_chars=32)
            st.caption(
                "Your teacher will check your details before approving your place."
            )
            if st.form_submit_button("Request enrollment", type="primary"):
                try:
                    new = db.join(uid, invite)
                except Conflict as exc:
                    st.warning(str(exc))
                except ValueError:
                    st.warning("Check the code with your teacher.")
                else:
                    st.query_params.clear()
                    flash(
                        "Request sent."
                        if new
                        else "You already joined or requested this class."
                    )
    else:
        settings(db, account)


def settings(db, account):
    uid = account["id"]
    info = db.get(
        "SELECT face IS NOT NULL AS has_photo,voice IS NOT NULL AS has_audio FROM people WHERE id=?",
        uid,
    )
    st.write("Face profile", "Enrolled" if info["has_photo"] else "Off")
    st.write("Voice profile", "Enrolled" if info["has_audio"] else "Off")
    st.caption(
        "Optional recognition for approved classes. Only the derived numerical templates are stored in the database. You can still use a manual register."
    )
    consent = st.checkbox(
        "I agree to the collection and use of these templates for class attendance."
    )
    if consent:
        camera = st.checkbox("Capture a face sample")
        record = st.checkbox("Record a voice sample")
        image = (
            st.camera_input("Face the camera alone in even light") if camera else None
        )
        audio = st.audio_input("Speak clearly for five seconds") if record else None
        gate = st.checkbox(
            "Also require a face check after password sign-in",
            value=bool(account["face_gate"]),
        )
        if gate:
            st.caption(
                "This extra check has no liveness detection. Make sure your school offers recovery if your face check fails."
            )
        if st.button("Save settings", type="primary"):
            if camera and not image or record and not audio:
                st.warning("Finish capturing the selected samples.")
                return
            try:
                fv = one_face(image.getvalue()) if image else None
                vv = get_voice_embedding(audio.getvalue()) if audio else None
                db.update_templates(uid, fv, vv, gate)
            except Exception:
                st.error(
                    "Use one well-lit face for verification and a clear speech sample for voice. No changes were confirmed."
                )
                return
            flash("Recognition preferences saved.")
    if info["has_photo"] or info["has_audio"]:
        remove = st.checkbox("Delete both templates and turn off the extra face check")
        if st.button("Remove recognition data", disabled=not remove):
            db.update_templates(uid, remove=True)
            flash("Templates deleted.")
