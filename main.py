#!/usr/bin/env python3
"""
Video Subtitle Translation System
Entry point for the Streamlit app.

Run with: streamlit run main.py

Author: Grzegorz Fijałkowski
"""

import streamlit as st
import sys
from pathlib import Path

# ensure project root is on path
sys.path.insert(0, str(Path(__file__).parent))


def main():
    st.set_page_config(
        page_title="Video Subtitle Translator",
        page_icon="🎬",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    from subtrans.ui.app import run_app
    run_app()


if __name__ == "__main__":
    main()
