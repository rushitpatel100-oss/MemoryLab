"""MemoryLab's shared workspace frame and native navigation."""

import streamlit as st

from ui.shared import configure_page

configure_page()
st.sidebar.header("MemoryLab")
st.sidebar.caption("Remember. Update. Find.")

navigation = st.navigation({
    "Workspace": [
        st.Page("pages/04_Home.py", title="Home", icon=":material/home:", default=True),
        st.Page("pages/00_Memories.py", title="Memories", icon=":material/bookmark:", url_path="memories"),
        st.Page("pages/02_Ask.py", title="Ask", icon=":material/search:", url_path="ask"),
    ],
    "Advanced": [
        st.Page("pages/01_Evaluation_Studio.py", title="Evaluation Studio",
                icon=":material/analytics:", url_path="Evaluation_Studio"),
        st.Page("pages/03_Experiments.py", title="Experiments", icon=":material/science:", url_path="experiments"),
    ],
})
st.sidebar.caption("Your memories are stored locally")
navigation.run()
