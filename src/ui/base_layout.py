"""Streamlit review panel shared by the offline demo and the staging adapter."""

import streamlit as st
from src.pipelines.logic import decisions
from html import escape


def theme():
    st.markdown(
        """
    <style>
    .block-container{max-width:1040px;padding-top:3.2rem;padding-bottom:3rem}
    .nx-brand{font:750 21px/1.35 system-ui;letter-spacing:-.7px;margin:0 0 18px}
    .nx-brand b{font-weight:750;color:#0b907c}
    .nx-symbol{background:#087465;color:white;display:inline-block;text-align:center;
      border-radius:10px;width:34px;padding:3px 0;margin-right:9px;letter-spacing:0}
    .nx-overline{font:700 12px/1.5 system-ui;letter-spacing:1.6px;color:#078875}
    .nx-hero{padding:24px 27px;background:#122c41;color:white;border-radius:17px;
       margin:3px 0 6px}
    .nx-hero strong{font:680 clamp(24px,3vw,31px)/1.35 system-ui;display:block;letter-spacing:-.7px}
    .nx-hero small{font:500 14px/1.6 system-ui;color:#c1d9df}
    .nx-hero .nx-overline{color:#78dec9;margin-bottom:8px}
    div[data-testid="stMetric"]{background:var(--background-color,transparent);padding:12px 18px;border:1px solid #879ca74d;border-radius:14px}
    div[data-testid="stMetricValue"]{font-size:1.75rem;font-weight:650}
    .stButton>button[kind="primary"],.stFormSubmitButton>button[kind="primary"]{
       background:#087465;border-color:#087465;color:white}
    @media(max-width:600px){.block-container{padding:3.5rem 1rem 2rem}.nx-hero{padding:18px}}
    div[data-testid="stForm"]{background:var(--background-color,transparent);border-radius:17px;padding:1.35rem}
    .nx-hero{position:relative;overflow:hidden;background:linear-gradient(110deg,#10293C 30%,#154D54)}
    .nx-hero:after{content:"";position:absolute;right:-42px;top:-90px;width:202px;height:202px;
        box-shadow:0 0 0 25px #61e9bf0f,0 0 0 48px #61e9bf0f,0 0 0 74px #61e9bf0f;
        border:1px solid #79f4cc44;border-radius:50%;pointer-events:none}
    .stButton button,.stFormSubmitButton button{min-height:2.7rem;border-radius:10px;font-weight:600}
    .nx-subject{font-size:1.15rem;font-weight:660;padding:5px 0}
    .nx-bar{height:8px;background:#d5e3e9;border-radius:6px;overflow:hidden}
    .nx-bar div{background:#087465;height:100%}
    .nx-hero strong,.nx-subject{overflow-wrap:anywhere}
    .nx-hero strong,.nx-hero small{position:relative;z-index:1}
    @media(max-width:640px){
      .block-container{padding:4rem 1rem 2rem}
      div[data-testid="stForm"]{padding:1rem}
      div[data-testid="stMetric"]{padding:.5rem .85rem}
      div[data-testid="stMetricValue"]{font-size:1.35rem}
      .stButton button,.stFormSubmitButton button{min-height:46px}
    }
    </style>
    """,
        unsafe_allow_html=True,
    )


def banner():
    st.markdown(
        '<div class="nx-brand"><span class="nx-symbol">N</span>Nexa<b>Attend</b></div>',
        unsafe_allow_html=True,
    )


def review(rows, roster, key, save, *, cards=False):
    """Always use the original roster to validate user-edited statuses."""
    st.subheader("Review attendance")

    def reset_confirmation():
        st.session_state["check_" + key] = False

    if cards:
        edited = []
        for row in rows:
            with st.container(border=True):
                st.text(row["Student"])
                st.caption(row["Account"])
                st.caption("Evidence · " + row["Evidence"])
                options = ["Review", "Present", "Absent"]
                status = st.radio(
                    "Attendance for " + row["Student"],
                    options,
                    index=options.index(row["Status"]),
                    horizontal=True,
                    label_visibility="collapsed",
                    key=f"mark_{key}_{row['ID']}",
                    on_change=reset_confirmation,
                )
                edited.append({**row, "Status": status})
    else:
        st.caption(
            "Select a status cell to change a mark. Resolve every Review before saving."
        )
        edited = st.data_editor(
            rows,
            key="grid_" + key,
            on_change=reset_confirmation,
            hide_index=True,
            disabled=["ID", "Student", "Evidence", "Account"],
            width="stretch",
            num_rows="fixed",
            column_config={
                "ID": st.column_config.NumberColumn(
                    label="Row", format="%d", width="small"
                ),
                "Evidence": st.column_config.TextColumn("Evidence", width="medium"),
                "Status": st.column_config.SelectboxColumn(
                    "Status",
                    options=["Review", "Present", "Absent"],
                    required=True,
                    width="medium",
                ),
            },
        )
    cols = st.columns(3)
    for col, choice in zip(cols, ["Present", "Absent", "Review"]):
        col.metric(choice, sum(row["Status"] == choice for row in edited))
    try:
        marks = decisions(edited, roster)
    except ValueError:
        marks = None
    if not marks:
        st.info("Resolve all review rows to enable saving.")
    checked = st.checkbox(
        "I checked the class, period and each mark.",
        key="check_" + key,
        disabled=not marks,
    )
    if st.button(
        "Save attendance",
        key="save_" + key,
        type="primary",
        disabled=not (marks and checked),
    ):
        result = save(marks)
        if result == "already_saved":
            st.info("This lecture already has these marks. No rows were added.")
        elif result == "saved":
            st.success("Saved one mark for each of the %d students." % len(marks))
        else:
            st.error("Save unconfirmed. Check the lecture before retrying.")


def hero(label, title, detail):
    st.markdown(
        f'<div class="nx-hero"><div class="nx-overline">{escape(label.upper())}</div>'
        f"<strong>{escape(title)}</strong><small>{escape(detail)}</small></div>",
        unsafe_allow_html=True,
    )


def subject_card(subject, attended, total):
    percent = round(100 * attended / total) if total else 0
    with st.container(border=True):
        s = escape(subject["name"])
        st.markdown(
            f'<div class="nx-overline">{escape(subject["code"])} · {escape(subject["section"])}</div>'
            f'<div class="nx-subject">{s}</div><div class="nx-bar"><div style="width:{percent}%"></div></div>',
            unsafe_allow_html=True,
        )
        st.caption(
            f"{percent}% attendance   ·   {attended} of {total} lectures"
            if total
            else "No lectures recorded"
        )


def flash(message):
    st.session_state.notice = message
    st.rerun()


def logout():
    demo_db = st.session_state.get("demo_db")
    st.session_state.clear()
    if demo_db is not None:
        st.session_state.demo_db = demo_db
    st.query_params.clear()
    st.rerun()
