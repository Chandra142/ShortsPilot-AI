"""ShortsPilot AI — Minimal Dark Studio Dashboard (Streamlit 1.69)."""

from __future__ import annotations

import streamlit as st

from dashboard.components import get_db, get_settings

st.set_page_config(
    page_title="ShortsPilot AI",
    page_icon=":material/movie_edit:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Initialize shared configuration and SQLite once per session.
settings = get_settings()
db = get_db()

# Strictly 4 main studio pages + compact Settings menu item.
pages = [
    st.Page(
        "dashboard/home.py",
        title="Home",
        icon=":material/home:",
        default=True,
        help="Quick overview of your channel, latest Short, and next scheduled run.",
    ),
    st.Page(
        "dashboard/create.py",
        title="Create",
        icon=":material/add_circle:",
        help="Generate a new Hindi motivational Short automatically from an optional topic.",
    ),
    st.Page(
        "dashboard/library.py",
        title="Library",
        icon=":material/video_library:",
        help="Watch, download, approve, upload privately, schedule, or manage your Shorts.",
    ),
    st.Page(
        "dashboard/schedule.py",
        title="Schedule",
        icon=":material/schedule:",
        help="Manage daily automatic video generation and publishing schedules.",
    ),
    st.Page(
        "dashboard/studio_settings.py",
        title="Settings",
        icon=":material/settings:",
        help="Advanced AI, YouTube account, quota, storage, backup, and log controls.",
    ),
]

current_page = st.navigation(pages, position="top")

st.title(current_page.title, icon=current_page.icon, anchor=False)
current_page.run()
