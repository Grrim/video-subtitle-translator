"""
Main Streamlit application.

This file has grown organically and could use some splitting,
but it works and the workflow is clear enough to follow.
"""

import os
import tempfile
import time
from typing import List, Dict, Any

import streamlit as st

from ..core.settings import AppSettings
from ..core.transcriber import Transcriber
from ..core.translator import Translator
from ..core.log import setup
from ..media.ffmpeg_ops import extract_audio, burn_subtitles, probe_video
from ..media.formats import SRTWriter, VTTWriter, ASSWriter, align_translation
from ..sync.timing import extract_word_timings, align_words, Sentence, WordTiming
from ..sync.blocks import stabilize_blocks, blocks_to_srt
from ..sync.audio_analysis import analyze_audio, compute_sync_offset, apply_offset
from ..sync.utterances import segment_utterances, pause_stats, Utterance
from ..sync.renderer import SubtitleRenderer, RenderConfig
from .widgets import video_uploader, language_selector, show_video, ProgressBar

log = setup(__name__)


def run_app():
    """Entry point called from main.py"""
    app = _App()
    app.run()


class _App:
    """
    Orchestrates the full pipeline. Not the cleanest separation of concerns
    but Streamlit's execution model makes proper MVC awkward anyway.
    """

    def __init__(self):
        cfg = AppSettings()
        self._transcriber = Transcriber(cfg.assemblyai_key) if cfg.assemblyai_key else None
        self._translator = Translator(cfg.deepl_key) if cfg.deepl_key else None
        self._renderer = SubtitleRenderer()

    def run(self):
        self._page_setup()
        if not self._check_config():
            st.stop()
        self._sidebar()
        self._main()

    def _page_setup(self):
        st.title("🎬 System Tłumaczenia Napisów Wideo")
        st.markdown(
            "**Profesjonalny system tłumaczenia mowy w treściach wideo**\n\n"
            "Wykorzystuje: 🎤 AssemblyAI (ASR) · 🌍 DeepL (MT) · 🎥 FFmpeg"
        )

    def _check_config(self) -> bool:
        missing = AppSettings.missing_keys()
        if not missing:
            return True
        st.error(f"❌ Brakuje kluczy API: {', '.join(missing)}")
        st.info(
            "Stwórz plik `.env` w katalogu projektu:\n```\n"
            "ASSEMBLYAI_API_KEY=...\nDEEPL_API_KEY=...\n```"
        )
        return False

    def _sidebar(self):
        with st.sidebar:
            st.header("⚙️ Ustawienia")

            target = language_selector()
            st.session_state.target_language = target

            st.subheader("🎯 Jakość")
            quality = st.selectbox("Jakość transkrypcji", ["standard", "premium"])
            formality = st.selectbox("Formalność", ["default", "more", "less"])

            st.subheader("🔍 Opcje przetwarzania")
            speakers = st.checkbox("Wykrywanie mówiących", True)
            audio_sync = st.checkbox("Synchronizacja audio", True)
            utterance_seg = st.checkbox("Segmentacja utterances", True)
            word_level = st.checkbox("Napisy word-level", True)
            adv_processing = st.checkbox("Zaawansowany post-processing", True)

            display_mode = st.selectbox(
                "Tryb wyświetlania",
                ["smooth_progressive", "stable_blocks", "fade_transitions",
                 "youtube_style", "individual"],
            )
            max_words = st.slider("Max słów na ekranie", 3, 15, 8)

            st.subheader("📝 Format")
            sub_format = st.selectbox("Format napisów", ["SRT", "VTT", "ASS"])
            max_chars = st.slider("Max znaków/linia", 20, 80, 42)
            sub_quality = st.selectbox("Jakość napisów", ["standard", "high", "premium"], index=1)

            st.session_state.update({
                "transcription_quality": quality,
                "translation_formality": formality,
                "enable_speaker_detection": speakers,
                "enable_audio_sync": audio_sync,
                "enable_utterance_segmentation": utterance_seg,
                "enable_word_level": word_level,
                "enable_advanced_processing": adv_processing,
                "word_display_mode": display_mode,
                "max_words_on_screen": max_words,
                "subtitle_format": sub_format,
                "max_chars_per_line": max_chars,
                "subtitle_quality": sub_quality,
            })

    def _main(self):
        uploaded = video_uploader()
        if uploaded is None:
            return

        # save to temp
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp:
            tmp.write(uploaded.read())
            video_path = tmp.name

        col1, col2 = st.columns([2, 1])
        with col1:
            st.subheader("📹 Podgląd")
            show_video(video_path)
            if st.button("🚀 Rozpocznij przetwarzanie", type="primary", use_container_width=True):
                self._process(video_path, uploaded.name)
        with col2:
            st.subheader("ℹ️ Info")
            info = probe_video(video_path)
            if info:
                st.write(f"**Nazwa:** {uploaded.name}")
                st.write(f"**Rozmiar:** {uploaded.size / 1048576:.1f} MB")
                st.write(f"**Czas:** {info.get('duration', '?')}")
                st.write(f"**Rozdzielczość:** {info.get('resolution', '?')}")

    def _process(self, video_path: str, filename: str):
        progress = ProgressBar()
        audio_path = None

        try:
            # 1. extract audio
            progress.update(0.1, "🎵 Ekstrakcja audio...")
            audio_path = extract_audio(video_path)

            # 2. transcribe
            progress.update(0.3, "🎤 Transkrypcja (AssemblyAI)...")
            transcript = self._transcriber.run(
                audio_path,
                speaker_labels=st.session_state.get("enable_speaker_detection", True),
            )

            # 3. translate
            progress.update(0.55, "🌍 Tłumaczenie (DeepL)...")
            translated = self._translator.translate(
                transcript["text"],
                target_lang=st.session_state.get("target_language", "PL"),
                formality=st.session_state.get("translation_formality", "default"),
            )

            # 4. audio sync (optional)
            if st.session_state.get("enable_audio_sync"):
                progress.update(0.65, "🔄 Synchronizacja audio...")
                transcript = self._apply_sync(audio_path, transcript, translated)

            # 5. utterance segmentation (optional)
            if st.session_state.get("enable_utterance_segmentation"):
                progress.update(0.72, "🗣️ Segmentacja utterances...")
                utts = segment_utterances(transcript)
                stats = pause_stats(utts)
                if stats:
                    st.info(
                        f"Wykryto {stats['total_pauses']} pauz "
                        f"(śr. {stats['average_pause']:.2f}s)"
                    )
                # update segments from utterances
                transcript["segments"] = [
                    {"text": u.text, "start": u.start, "end": u.end,
                     "confidence": u.confidence, "speaker": u.speaker,
                     "words": u.words}
                    for u in utts
                ]

            # 6. generate subtitles
            progress.update(0.8, "📝 Generowanie napisów...")
            subtitle_content = self._generate_subtitles(transcript, translated, audio_path)

            # 7. burn into video
            progress.update(0.9, "🎬 Tworzenie wideo z napisami...")
            fmt = st.session_state.get("subtitle_format", "SRT")
            output_path = burn_subtitles(video_path, subtitle_content, fmt.lower())

            progress.done()
            self._show_results(output_path, subtitle_content, filename)

        except Exception as e:
            log.error("Processing failed: %s", e, exc_info=True)
            st.error(f"❌ Błąd: {e}")
        finally:
            # cleanup
            for p in [video_path, audio_path]:
                if p and os.path.exists(p):
                    try:
                        os.unlink(p)
                    except OSError:
                        pass

    def _apply_sync(self, audio_path: str, transcript: Dict, translated: str) -> Dict:
        """Run audio analysis and apply sync correction."""
        profile = analyze_audio(audio_path)

        # build segments with translated text for sync
        segments = transcript["segments"]
        words = translated.split()
        per_seg = max(1, len(words) // len(segments))

        sync_segs = []
        for i, seg in enumerate(segments):
            s = seg.copy()
            start_w = i * per_seg
            end_w = len(words) if i == len(segments) - 1 else (i + 1) * per_seg
            s["text"] = " ".join(words[start_w:end_w])
            sync_segs.append(s)

        result = compute_sync_offset(profile, sync_segs)

        if result.confidence > 0.3:
            corrected = apply_offset(sync_segs, result)
            transcript["segments"] = corrected
            if result.confidence > 0.6:
                st.success(f"🎯 Sync: {result.offset_seconds:.2f}s ({result.method}, {result.confidence:.0%})")
            else:
                st.info(f"🎯 Sync (przybliżony): {result.offset_seconds:.2f}s ({result.confidence:.0%})")
        else:
            st.warning("⚠️ Niska pewność synchronizacji - używam oryginalnych czasów")

        return transcript

    def _generate_subtitles(self, transcript: Dict, translated: str, audio_path: str) -> str:
        """Generate subtitle content based on current settings."""
        use_word_level = st.session_state.get("enable_word_level", True)
        mode = st.session_state.get("word_display_mode", "smooth_progressive")
        quality = st.session_state.get("subtitle_quality", "high")
        fmt = st.session_state.get("subtitle_format", "SRT")

        if use_word_level:
            return self._word_level_subs(transcript, translated, audio_path, mode, quality)
        else:
            return self._traditional_subs(transcript, translated, fmt)

    def _word_level_subs(
        self, transcript: Dict, translated: str,
        audio_path: str, mode: str, quality: str,
    ) -> str:
        """Generate word-level subtitles."""
        use_adv = st.session_state.get("enable_advanced_processing", True)

        if use_adv:
            # stabilized blocks approach
            word_timings = extract_word_timings(transcript)
            blocks = stabilize_blocks(word_timings, audio_path=audio_path)

            if blocks:
                st.success(f"✅ {len(blocks)} stabilizowanych bloków")
                # convert to renderer format
                word_segments = self._blocks_to_render_format(blocks)
            else:
                # fallback
                word_segments = self._basic_word_segments(transcript, translated)
        else:
            word_segments = self._basic_word_segments(transcript, translated)

        # choose output
        if mode in ("smooth_progressive", "stable_blocks", "fade_transitions"):
            if quality == "premium":
                return self._renderer.render_ass(word_segments)
            else:
                return self._renderer.render_srt(word_segments, mode)
        elif mode == "youtube_style":
            return self._youtube_srt(word_segments)
        else:
            return self._individual_srt(word_segments)

    def _traditional_subs(self, transcript: Dict, translated: str, fmt: str) -> str:
        """Traditional segment-based subtitles."""
        max_chars = st.session_state.get("max_chars_per_line", 42)
        segments = align_translation(transcript["segments"], translated, max_chars)

        if fmt.upper() == "VTT":
            return VTTWriter().write(segments)
        elif fmt.upper() == "ASS":
            return ASSWriter().write(segments)
        return SRTWriter().write(segments)

    def _basic_word_segments(self, transcript: Dict, translated: str) -> List[Dict]:
        """Create word segments from timing + translation alignment."""
        word_timings = extract_word_timings(transcript)
        sentences = align_words(
            word_timings, translated,
            max_words_per_group=st.session_state.get("max_words_on_screen", 8),
        )
        # convert Sentence objects to dicts for renderer
        out = []
        for sent in sentences:
            words_list = [
                {"word": w.word, "start": w.start, "end": w.end,
                 "confidence": w.confidence, "speaker": w.speaker}
                for w in sent.words
            ]
            out.append({"words": words_list, "complete_text": sent.text})
        return out

    def _blocks_to_render_format(self, blocks) -> List[Dict]:
        out = []
        for blk in blocks:
            words_list = [
                {"word": w.word, "start": w.start, "end": w.end,
                 "confidence": w.confidence, "speaker": w.speaker}
                for w in blk.words
            ]
            out.append({
                "words": words_list,
                "complete_text": " ".join(w.word for w in blk.words),
            })
        return out

    def _youtube_srt(self, segments: List[Dict]) -> str:
        """Progressive SRT - words accumulate like YouTube captions."""
        max_w = st.session_state.get("max_words_on_screen", 8)
        lines = []
        idx = 1
        for seg in segments:
            words = seg.get("words", [])
            for wi, w in enumerate(words):
                visible = words[max(0, wi - max_w + 1):wi + 1]
                text = " ".join(v.get("word", "") for v in visible)
                lines.append(str(idx))
                lines.append(f"{_ts(w['start'])} --> {_ts(w['end'])}")
                lines.append(text)
                lines.append("")
                idx += 1
        return "\n".join(lines)

    def _individual_srt(self, segments: List[Dict]) -> str:
        """One word at a time."""
        lines = []
        idx = 1
        for seg in segments:
            for w in seg.get("words", []):
                lines.append(str(idx))
                lines.append(f"{_ts(w['start'])} --> {_ts(w['end'])}")
                lines.append(w.get("word", ""))
                lines.append("")
                idx += 1
        return "\n".join(lines)

    def _show_results(self, video_path: str, subs: str, orig_name: str):
        st.success("🎉 Przetwarzanie zakończone!")

        c1, c2 = st.columns(2)
        with c1:
            st.subheader("🎬 Wideo z napisami")
            show_video(video_path)
            with open(video_path, "rb") as f:
                st.download_button(
                    "📥 Pobierz wideo", f.read(),
                    file_name=f"translated_{orig_name}", mime="video/mp4",
                )
        with c2:
            st.subheader("📝 Napisy")
            st.text_area("Wygenerowane napisy:", subs, height=300)
            fmt = st.session_state.get("subtitle_format", "srt").lower()
            stem = orig_name.rsplit(".", 1)[0]
            st.download_button(
                "📥 Pobierz napisy", subs,
                file_name=f"subtitles_{stem}.{fmt}", mime="text/plain",
            )


def _ts(s: float) -> str:
    t = int(s)
    ms = int((s - t) * 1000)
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d},{ms:03d}"
