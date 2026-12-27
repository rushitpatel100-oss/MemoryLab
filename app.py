"""MemoryLab's shared workspace frame and native navigation."""

import streamlit as st

from ui.shared import configure_page

configure_page()
st.sidebar.header("MemoryLab")
st.sidebar.caption("Local memory & AI evaluation")

navigation = st.navigation({
    "Workspace": [
        st.Page("pages/00_Memories.py", title="Memories", icon=":material/database:", default=True),
        st.Page("pages/02_Ask.py", title="Ask", icon=":material/search:", url_path="ask"),
        st.Page("pages/01_Evaluation_Studio.py", title="Evaluation Studio",
                icon=":material/analytics:", url_path="Evaluation_Studio"),
    ],
    "Research": [
        st.Page("pages/03_Experiments.py", title="Experiments", icon=":material/science:", url_path="experiments"),
    ],
})
st.sidebar.caption("Local storage · Configurable Ollama models")
navigation.run()
