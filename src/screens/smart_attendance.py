"""Photo and audio inputs for a single teacher-selected lecture."""

import streamlit as st


def capture_media(db, teacher, sid, key):
    mode = st.radio(
        "Attendance method",
        ["Manual / check-in", "Classroom photo", "Voice attendance", "Photo + voice"],
        horizontal=True,
        key="method_" + key,
    )
    if mode == "Manual / check-in":
        return [], None, None, True
    photo = mode != "Voice attendance"
    voice = mode != "Classroom photo"
    # Get readiness counts only. No templates are loaded until the teacher confirms.
    stats = db.get(
        """SELECT count(p.face) AS faces,count(p.voice) AS voices,count(*) AS total
           FROM members m JOIN subjects s ON s.id=m.subject JOIN people p ON m.student=p.id
           WHERE s.teacher=? AND m.subject=? AND m.approved=1""",
        teacher,
        sid,
    )
    st.caption(
        f"Of {stats['total']} approved students, {stats['faces']} have a face sample and {stats['voices']} have a voice sample."
    )
    if (photo and not stats["faces"]) or (voice and not stats["voices"]):
        st.warning(
            "This method needs enrolled samples. Students can add them in Recognition settings. You can also choose Manual / check-in."
        )
        return [], None, None, False
    if not st.checkbox(
        "I have permission to process everyone in these recordings.",
        key="consent_" + key + "_" + mode,
    ):
        return [], None, None, False
    camera = audio = None
    uploads = []
    ready = True
    if photo:
        st.caption(
            "Ask everyone to face the camera in good light. For large classes, add closer photos of each section. Up to eight photos total."
        )
        source = st.radio(
            "Photo source",
            ["Camera", "Upload photos"],
            horizontal=True,
            key="source_" + key,
        )
        if source == "Camera":
            camera = st.camera_input("Take a class photo", key="shot_" + key)
        if source == "Upload photos" or camera:
            uploads = st.file_uploader(
                "Classroom photos",
                type=["jpg", "jpeg", "png"],
                accept_multiple_files=True,
                key="files_" + key,
            )
        count = len(uploads or []) + int(camera is not None)
        if count > 8:
            st.warning("Remove a photo to stay within the eight-photo limit.")
        ready = 1 <= count <= 8
    if voice:
        st.caption(
            "Have students speak one at a time for 3–5 seconds each, with a pause between speakers. Limit each recording to 90 seconds. Confirm voice matches manually."
        )
        audio = st.audio_input("Record the class roll call", key="clip_" + key)
        ready = ready and audio is not None
    return uploads, camera, audio, ready


def results(stats):
    if not stats:
        return
    st.subheader("Recognition results")
    a, b, c = st.columns(3)
    a.metric("Faces detected", stats["detected"])
    b.metric("Photo matches", stats["matched"])
    c.metric("Voice matches", stats["voices"])
    if stats["photos"] and not stats["detected"]:
        st.warning(
            "No faces detected. Discard the draft and try a closer photo, or check the register manually."
        )
    if stats["audio"] and not stats["voices"]:
        st.info(
            "No clear voice match. Review the register or retry with one speaker at a time."
        )
    st.caption(
        "Each student appears once. Check suggestions against the people in the room. Unclear faces and voice-only suggestions need your decision."
    )
