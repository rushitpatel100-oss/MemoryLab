"""Beginner-first home and an interactive, isolated memory example."""

import sqlite3

import streamlit as st

from guided_demo import LAST_STEP, QUESTION, build_demo
from runtime_config import load_runtime_config
from ui.shared import demo_notice, error_feedback


def _open_memories(tab: str):
    st.session_state["memory_entry_intent"] = tab
    st.switch_page("pages/00_Memories.py")


def _set_step(step: int):
    st.session_state["guided_demo_step"] = step


def render_home():
    try:
        demo_notice(load_runtime_config())
    except (OSError, ValueError) as exc:
        error_feedback("Your memory workspace needs attention.", exc,
                       "Check your settings before saving. You can still try the example below.")
    with st.container(key="home_hero"):
        intro, example = st.columns([3, 2], vertical_alignment="center")
        with intro:
            st.title("Remember what matters")
            st.markdown("Save the little things. Keep them up to date. Find them again when you need them.")
            if st.button("Remember something", type="primary", width="stretch"):
                _open_memories("Add or update")
            if st.button("Ask MemoryLab", width="stretch"):
                st.switch_page("pages/02_Ask.py")
        with example:
            # Static illustrative text only; no database/user content is rendered as HTML.
            st.html("""
                <div class="memorylab-example">
                  <div class="example-label">Your memory, up to date</div>
                  <div class="example-subject">House keys</div>
                  <div class="example-old"><span>Previous location</span><s>Kitchen counter</s></div>
                  <div class="example-arrow" aria-hidden="true">↓</div>
                  <div class="example-current"><span>Current location</span><strong>Hallway drawer</strong></div>
                  <div class="example-detail">Still remembered: blue keyring</div>
                </div>
            """)
    st.caption("Your memories stay in your configured local database. No account or AI model is needed to save or search by keyword.")
    if st.button("Browse saved memories", icon=":material/folder_open:"):
        _open_memories("Library")

    st.divider()
    st.header("Try it yourself")
    st.markdown("Imagine you misplaced your house keys. See how MemoryLab remembers a detail, updates it, and finds the latest information.")
    with st.container(key="guided_demo", border=True):
        st.caption("PRACTICE MODE · Fictional example only. Your own memories won't change.")
        step = st.session_state.get("guided_demo_step", 0)
        steps = (
            ("Let's remember something", "Your keys are on the kitchen counter, and they have a blue keyring.",
             "Save two example memories"),
            ("Now imagine the keys have moved", "Change the location without losing the detail about the blue keyring.",
             "Move the keys to the drawer"),
            ("Your memory is up to date", "The old location stays in history, while the new location becomes current.",
             "Ask where my keys are"),
            ("You found your keys!", "The search uses current memories only. Old locations remain available in history.",
             "Start again"),
        )
        try:
            snapshot = build_demo(step)
        except (OSError, ValueError, sqlite3.Error) as exc:
            error_feedback("The example could not load.", exc, "Restart the example to try again.")
            st.button("Restart example", on_click=_set_step, args=(0,))
            return
        st.progress(step / LAST_STEP, text=f"{step} of {LAST_STEP} steps completed")
        action, preview = st.columns([1, 1], vertical_alignment="top")
        with action:
            heading, explanation, label = steps[step]
            st.subheader(heading)
            st.write(explanation)
            if step == LAST_STEP:
                st.success("Example complete")
            st.button(label, type="primary", width="stretch",
                      on_click=_set_step, args=((step + 1) % (LAST_STEP + 1),))
        with preview:
            if step == LAST_STEP:
                st.markdown("**Question**")
                st.text(QUESTION)
                st.markdown("**Matching current memories**")
                for fact in snapshot.matches:
                    st.text(fact)
            elif not snapshot.memories:
                st.markdown("**Your example memory**")
                st.caption("Nothing saved yet. Select the button to begin.")
            else:
                st.markdown("**Your example memory**")
                for memory in snapshot.memories:
                    with st.container(border=True):
                        st.caption("Current memory" if memory.current else "Previous version")
                        st.text(memory.fact)
    with st.expander("Want to see how MemoryLab is tested?"):
        st.write("Evaluation Studio checks whether searches return the right evidence. Experiments compare different ways of handling memory changes.")
        st.page_link("pages/01_Evaluation_Studio.py", label="Open Evaluation Studio", icon=":material/analytics:")
        st.page_link("pages/03_Experiments.py", label="Open Experiments", icon=":material/science:")
