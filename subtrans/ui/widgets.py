"""
Streamlit UI widgets.

These used to be separate files but honestly they're small enough
to live together. The LanguageSelector is the most complex one.
"""

import streamlit as st
import time
from pathlib import Path
from typing import Optional

from ..core.settings import AppSettings


# -- File Upload --

def video_uploader() -> Optional[st.runtime.uploaded_file_manager.UploadedFile]:
    """Render video upload widget. Returns uploaded file or None."""
    cfg = AppSettings()

    st.subheader("📁 Przesyłanie pliku wideo")

    with st.expander("ℹ️ Obsługiwane formaty", expanded=False):
        fmts = ", ".join(f".{f}" for f in cfg.VIDEO_EXTENSIONS)
        st.write(f"**Formaty:** {fmts}")
        st.write(f"**Max rozmiar:** {cfg.max_upload_mb} MB")

    uploaded = st.file_uploader(
        "Wybierz plik wideo",
        type=list(cfg.VIDEO_EXTENSIONS),
        help=f"Max {cfg.max_upload_mb} MB",
    )

    if uploaded is None:
        return None

    size_mb = uploaded.size / (1024 * 1024)
    if size_mb > cfg.max_upload_mb:
        st.error(f"❌ Plik za duży ({size_mb:.0f} MB > {cfg.max_upload_mb} MB)")
        return None

    c1, c2, c3 = st.columns(3)
    c1.metric("Nazwa", uploaded.name)
    c2.metric("Rozmiar", f"{size_mb:.1f} MB")
    c3.metric("Typ", uploaded.type or "video")

    return uploaded


# -- Language Selector --

def language_selector() -> str:
    """Render target language dropdown. Returns language code."""
    st.subheader("🌍 Język docelowy")

    options = {f"{name} ({code})": code for code, name in AppSettings.LANGUAGES.items()}
    default_key = "Polski (PL)"
    if default_key not in options:
        default_key = list(options.keys())[0]

    selected = st.selectbox(
        "Wybierz język napisów:",
        list(options.keys()),
        index=list(options.keys()).index(default_key),
    )

    code = options[selected]
    st.info(f"🎯 Napisy w języku: **{AppSettings.LANGUAGES.get(code, code)}**")
    return code


# -- Video Player --

def show_video(path: str):
    """Display video player."""
    if not Path(path).exists():
        st.error("❌ Plik wideo nie znaleziony")
        return
    try:
        with open(path, "rb") as f:
            st.video(f.read())
    except Exception as e:
        st.error(f"❌ Błąd ładowania wideo: {e}")


# -- Progress --

class ProgressBar:
    """Simple progress tracker with elapsed time."""

    def __init__(self):
        st.subheader("🔄 Postęp przetwarzania")
        self._bar = st.progress(0)
        self._status = st.empty()
        self._time = st.empty()
        self._t0 = time.time()

    def update(self, pct: float, msg: str):
        self._bar.progress(pct)
        self._status.text(msg)
        elapsed = time.time() - self._t0
        self._time.text(f"⏱️ {elapsed:.1f}s")
        time.sleep(0.05)  # let streamlit refresh

    def done(self, msg="✅ Gotowe!"):
        self._bar.progress(1.0)
        self._status.success(msg)
        total = time.time() - self._t0
        self._time.success(f"✅ Czas: {total:.1f}s")

    def fail(self, msg):
        self._status.error(f"❌ {msg}")
