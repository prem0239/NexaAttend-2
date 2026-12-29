from src.database import checkins
from src.screens.checkins import show_window
from src.screens.pass_recovery import teacher_requests
from datetime import datetime, timezone, timedelta
import io
from uuid import uuid4
from src.screens import reports
import streamlit as st
from src.pipelines.attendance import classroom
from src.ui.base_layout import hero, flash, review


def teacher_screen(cfg, db, account):
    uid = account["id"]
    subjects = db.subjects(uid)
    hero(
        "Teacher workspace",
        account["name"],
        f"{len(subjects)} subjects   ·   {sum(s['total'] for s in subjects)} lectures recorded",
    )
    options = ["Attendance", "Classes", "Records"]
    tab = st.radio(
        "Teacher navigation",
        options,
        index=0 if subjects else 1,
        horizontal=True,
        label_visibility="collapsed",
    )
    if tab == "Classes":
        with st.expander("Create a subject", expanded=not subjects):
            with st.form("create_subject", clear_on_submit=True):
                name = st.text_input("Subject name", max_chars=80)
                a, b = st.columns(2)
                code = a.text_input("Subject code", max_chars=24)
                section = b.text_input("Section", max_chars=24)
                if st.form_submit_button("Create subject", type="primary"):
                    if name.strip() and code.strip() and section.strip():
                        db.create_subject(uid, name, code, section)
                        flash("Subject created. Share the join code with your class.")
                    else:
                        st.warning("Fill in all three fields.")
    if not subjects:
        st.info(
            "Start in Classes by creating a subject. You can then approve students."
        )
        return
    choices = {s["id"]: s for s in subjects}

    def label(sid):
        s = choices[sid]
        return f"{s['name']} · {s['code']} · {s['section']}"

    sid = st.selectbox("Subject", list(choices), format_func=label, key="subject")
    selected = choices[sid]
    if tab == "Classes":
        manage(cfg, db, uid, selected)
    elif tab == "Records":
        records(db, uid, selected)
    else:
        capture(cfg, db, uid, selected)


def manage(cfg, db, uid, subject):
    import segno

    sid = subject["id"]
    with st.container(border=True):
        code = subject["invite"]
        st.caption("Class join code")
        if not cfg.demo:
            st.write(
                "Share this code with your class. Students choose New student and enter their name and roll number."
            )
        st.code(code, language=None)
        if cfg.public_url or cfg.demo:
            with st.expander("Share QR code"):
                link = (
                    cfg.public_url + "/?join_code=" + code if cfg.public_url else code
                )
                stream = io.BytesIO()
                segno.make(link, micro=False).save(
                    stream, kind="png", scale=6, border=4
                )
                st.image(stream.getvalue(), width=170)
                st.code(link, language=None)
                if cfg.demo:
                    st.caption("The demo code is only valid in this browser session.")
    if not cfg.demo:
        teacher_requests(db, uid, sid)
    pending = db.roster(uid, sid, 0)
    if pending:
        st.subheader("Pending approval")
        st.caption(
            "Check the class list and match the student’s on-screen reference in person. Never ask for their private pass."
        )
        for p in pending:
            a, b, c = st.columns([3, 1, 1])
            a.text(p["name"])
            a.caption(
                ("Email" if "@" in p["email"] else "Roll · Reference")
                + "   "
                + p["email"]
            )
            for button, action in ((b, "approve"), (c, "remove")):
                if button.button(
                    "Approve" if action == "approve" else "Decline",
                    key=action + sid + p["id"],
                ):
                    db.membership(uid, sid, p["id"], action)
                    flash("Roster updated.")
    people = db.roster(uid, sid)
    st.subheader(f"Enrolled students ({len(people)})")
    if people:
        st.dataframe(
            [
                {"Name": r["name"], "Roll · Reference or email": r["email"]}
                for r in people
            ],
            width="stretch",
            hide_index=True,
        )
        with st.expander("Remove a student"):
            selectable = {p["id"]: p["name"] + " · " + p["email"] for p in people}
            target = st.selectbox(
                "Account", list(selectable), format_func=selectable.get, index=None
            )
            if st.button("Remove from class", disabled=not target):
                db.membership(uid, sid, target, "remove")
                flash("Student removed. Existing records were retained.")
    else:
        st.caption("Approved students will appear here.")


def capture(cfg, db, uid, subject):
    sid = subject["id"]
    a, b, c = st.columns([2, 1, 1], vertical_alignment="center")
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    day = a.date_input("Lecture date", today, max_value=today)
    period = b.selectbox("Period", list(range(1, 25)))
    c.metric("Students", subject["enrolled"])
    if not day:
        return
    stamp = day.isoformat()
    scope = (uid, sid, stamp, period)
    if st.session_state.get("scope") != scope:
        st.session_state.pop("draft", None)
        st.session_state.scope = scope
        st.session_state.capture_key = uuid4().hex
    key = st.session_state.capture_key
    already = db.get(
        "SELECT 1 AS found FROM lectures WHERE subject=? AND day=? AND period=?",
        sid,
        stamp,
        period,
    )
    if already:
        st.session_state.pop("draft", None)
        st.info(
            "Attendance is saved for this lecture. Select a different period for another class."
        )
        records(db, uid, subject, (stamp, period))
        return
    if not subject["enrolled"]:
        st.info("Approve enrollment requests in Classes to take attendance.")
        return
    if "draft" not in st.session_state:
        if not cfg.demo and day == today:
            show_window(db, uid, sid, stamp, period, subject["enrolled"])
        uploads = []
        camera = audio = None
        sample = False
        allow = True
        if cfg.demo:
            sample = (
                st.radio(
                    "Attendance method",
                    ["Sample photo and voice matches", "Manual register"],
                    horizontal=True,
                )
                == "Sample photo and voice matches"
            )
            if sample:
                st.caption(
                    "Two sample photos and one voice clip. Asha appears twice. Jay and Meera look similar."
                )
        elif cfg.biometrics:
            ai = st.toggle("Suggest matches from photos or audio")
            if ai:
                allow = st.checkbox(
                    "I have permission to process everyone in these recordings."
                )
                if allow:
                    uploads = st.file_uploader(
                        "Classroom photos",
                        type=["jpg", "jpeg", "png"],
                        accept_multiple_files=True,
                        key="files_" + key,
                    )
                    if st.toggle("Use camera", key="cam_" + key):
                        camera = st.camera_input(
                            "Take a class photo", key="shot_" + key
                        )
                    if st.toggle("Use voice attendance", key="voice_" + key):
                        audio = st.audio_input(
                            "Record each person separately with pauses",
                            key="clip_" + key,
                        )
                    st.caption(
                        "Up to 8 photos including the camera. Keep the voice clip under 90 seconds. Voice matches require review."
                    )
                    if len(uploads or []) + int(camera is not None) > 8:
                        st.warning(
                            "Remove a photo to stay within the eight-photo limit."
                        )
                        allow = False
                    elif not (uploads or camera or audio):
                        st.info(
                            "Add a photo or a recording, or turn off suggestions to review manually."
                        )
                        allow = False
        cards = st.toggle(
            "Mobile review",
            help="Show one card per student instead of a wide table.",
            key="cards_" + key,
        )
        if not st.button(
            "Review attendance",
            type="primary",
            icon=":material/fact_check:",
            disabled=not allow,
        ):
            return
        images = [u.getvalue() for u in (uploads or [])]
        if camera:
            images.append(camera.getvalue())
        use_profiles = bool(images or audio)
        roster = db.roster(uid, sid, profiles=use_profiles)
        if not roster:
            st.info("The roster changed. Please reload.")
            return
        if images and not any(p.get("face") for p in roster):
            st.warning(
                "This class has no enrolled face samples. Use the manual register or ask students to enroll in Recognition settings."
            )
            return
        if audio and not any(p.get("voice") for p in roster):
            st.warning(
                "This class has no enrolled voice samples. Remove the recording or ask students to enroll in Recognition settings."
            )
            return
        try:
            with st.spinner("Preparing the class register…"):
                rows, unknown, duplicates = classroom(
                    roster,
                    images,
                    audio.getvalue() if audio else None,
                    cfg,
                    sample=sample,
                )
        except Exception as exc:
            print("Media processing failed", type(exc).__name__)
            st.error(
                "Could not prepare matches. Check the files or turn off suggestions and use the manual register."
            )
            return
        submitted = (
            checkins.close_for_review(db, uid, sid, stamp, period)
            if not cfg.demo
            else set()
        )
        for row in rows:
            if roster[row["ID"] - 1]["id"] in submitted:
                evidence = row["Evidence"]
                row["Evidence"] = (
                    "Student check-in"
                    if evidence == "No match"
                    else evidence + " + Student check-in"
                )
                if "Ambiguous face" not in evidence:
                    row["Status"] = "Present"
        st.session_state.review_cards = cards
        st.session_state.draft = (
            submitted,
            scope,
            rows,
            [p["id"] for p in roster],
            unknown,
            duplicates,
        )
        st.rerun()
    if len(st.session_state.draft) != 6:
        st.session_state.pop("draft")
        st.rerun()
    submitted, original, rows, ids, unknown, duplicates = st.session_state.draft
    if submitted:
        st.info(
            f"{len(submitted)} student check-in(s). Verify who is in the room before saving. A code can be shared."
        )
    if original != scope:
        st.error("Class changed. Restart your review.")
        return
    if st.button("Discard draft", type="tertiary", icon=":material/close:"):
        st.session_state.pop("draft")
        st.session_state.capture_key = uuid4().hex
        st.rerun()
    if unknown or duplicates:
        st.caption(
            f"Unassigned faces: {unknown}   ·   Repeated files skipped: {duplicates}"
        )

    def save(marks):
        mapped = {ids[m["student_id"] - 1]: m["is_present"] for m in marks}
        result = db.save(uid, sid, stamp, period, mapped, reviewed_checkins=submitted)
        st.session_state.pop("draft", None)
        flash(
            "Already saved. No extra rows added."
            if result == "already_saved"
            else f"Saved attendance for {len(mapped)} students."
        )

    review(
        rows,
        set(range(1, len(ids) + 1)),
        key,
        save,
        cards=st.session_state.get("review_cards", False),
    )


def records(db, uid, subject, lecture=None):
    rows = db.records(uid, subject["id"])
    if not rows:
        st.info("No saved lectures for this class yet.")
        return
    if not lecture:
        rows = reports.month_filter(rows, "teacher_month_" + subject["id"])
        if not rows:
            st.info("No lectures for this month.")
            return
        if (
            st.radio("Report", ["Lecture details", "Student summary"], horizontal=True)
            == "Student summary"
        ):
            totals = reports.summary(rows)
            st.caption(
                f"{len(totals)} students · Percentages include only lectures with a saved mark for each student."
            )
            reports.render(totals, "student_summary.csv")
            return
        options = list(dict.fromkeys((r["day"], r["period"]) for r in rows))
        lecture = st.selectbox(
            "Filter records",
            [None] + options,
            format_func=lambda x: (
                "All lectures" if not x else f"{x[0]} · Period {x[1]}"
            ),
        )
    filtered = [r for r in rows if not lecture or (r["day"], r["period"]) == lecture]
    n = sum(r["present"] for r in filtered)
    st.caption(
        f"{n} present   ·   {len(filtered) - n} absent   ·   {len(filtered)} marks"
    )
    reports.render(
        [
            {
                "Date": r["day"],
                "Period": r["period"],
                "Student": r["name"],
                "Roll · Reference or email": r["email"],
                "Status": "Present" if r["present"] else "Absent",
            }
            for r in filtered
        ],
        "attendance.csv",
    )
