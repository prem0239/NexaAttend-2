"""Build reports only from records already authorized for this workspace."""

import pandas as pd
import streamlit as st


def csv_safe(v):
    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + v
    return v


def month_filter(rows, key):
    months = sorted({r["day"][:7] for r in rows}, reverse=True)
    selected = st.selectbox(
        "Month", [""] + months, format_func=lambda m: m or "All months", key=key
    )
    return [r for r in rows if r["day"].startswith(selected)]


def summary(rows):
    # The public account label is unique, even for two people with the same name.
    groups = {}
    for r in rows:
        row = groups.setdefault(
            r["email"],
            {
                "Student": r["name"],
                "Roll · Reference or email": r["email"],
                "Lectures": 0,
                "Present": 0,
                "Absent": 0,
            },
        )
        row["Lectures"] += 1
        row["Present" if r["present"] else "Absent"] += 1
    for row in groups.values():
        row["Attendance"] = f"{row['Present'] / row['Lectures']:.1%}"
    return sorted(
        groups.values(),
        key=lambda r: (r["Student"].casefold(), r["Roll · Reference or email"]),
    )


def render(rows, filename):
    frame = pd.DataFrame(rows)
    st.dataframe(frame, width="stretch", hide_index=True)
    st.download_button(
        "Download CSV",
        frame.map(csv_safe).to_csv(index=False).encode("utf-8-sig"),
        file_name=filename,
        mime="text/csv",
        icon=":material/download:",
    )
