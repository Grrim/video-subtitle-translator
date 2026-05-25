"""
AssemblyAI transcription wrapper.

We enable basically everything the API offers because the thesis
requires demonstrating all available features. In production you'd
probably trim this down.
"""

import os
import time
from typing import Dict, Any, List, Optional

import assemblyai as aai

from .log import setup

log = setup(__name__)


class Transcriber:
    """Wraps AssemblyAI transcription with all the bells and whistles."""

    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("AssemblyAI API key required")
        self._key = api_key
        os.environ["ASSEMBLYAI_API_KEY"] = api_key
        aai.settings.api_key = api_key

        self._timings: List[float] = []
        self._confidences: List[float] = []

    def run(
        self,
        audio_path: str,
        *,
        language: str = "auto",
        speaker_labels: bool = True,
    ) -> Dict[str, Any]:
        """
        Transcribe an audio file. Returns a dict with text, segments, words, etc.

        Raises on failure rather than returning partial results.
        """
        t0 = time.time()
        log.info("Starting transcription: %s", audio_path)

        cfg = aai.TranscriptionConfig(
            language_code=language if language != "auto" else None,
            language_detection=(language == "auto"),
            punctuate=True,
            format_text=True,
            speaker_labels=speaker_labels,
            speakers_expected=None,
            dual_channel=False,
            word_boost=[],
            boost_param="high",
            auto_highlights=True,
            auto_chapters=True,
            sentiment_analysis=True,
            entity_detection=True,
            iab_categories=True,
            content_safety=True,
            filter_profanity=False,
            redact_pii=False,
            redact_pii_audio=False,
            redact_pii_policies=None,
            redact_pii_sub="***",
            audio_start_from=None,
            audio_end_at=None,
            webhook_url=None,
            webhook_auth_header_name=None,
            webhook_auth_header_value=None,
            speech_threshold=None,
            disfluencies=False,
        )

        transcriber = aai.Transcriber(config=cfg)
        transcript = transcriber.transcribe(audio_path)

        if transcript.status == aai.TranscriptStatus.error:
            raise RuntimeError(f"Transcription failed: {transcript.error}")

        elapsed = time.time() - t0
        self._timings.append(elapsed)

        confidence = getattr(transcript, "confidence", 0.0) or 0.0
        self._confidences.append(confidence)

        result = self._build_result(transcript, elapsed, speaker_labels)

        # premium features - attach if available
        self._attach_highlights(transcript, result)
        self._attach_sentiment(transcript, result)
        self._attach_entities(transcript, result)
        self._attach_chapters(transcript, result)
        self._attach_categories(transcript, result)
        self._attach_safety(transcript, result)

        log.info(
            "Transcription done: %d chars, %d words, %.1fs",
            len(result["text"]),
            len(result.get("words", [])),
            elapsed,
        )
        return result

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _build_result(self, transcript, elapsed: float, use_speakers: bool) -> Dict[str, Any]:
        confidence = getattr(transcript, "confidence", 0.0) or 0.0
        audio_dur = getattr(transcript, "audio_duration", 0) or 0

        return {
            "id": getattr(transcript, "id", "unknown"),
            "text": transcript.text or "",
            "confidence": confidence,
            "language_code": getattr(transcript, "language_code", "unknown"),
            "audio_duration": audio_dur,
            "segments": self._extract_segments(transcript, use_speakers),
            "words": self._extract_words(transcript),
            "processing_time": elapsed,
            "quality_metrics": {
                "confidence_score": confidence,
                "processing_time": elapsed,
                "word_count": len(transcript.text.split()) if transcript.text else 0,
                "audio_duration_seconds": audio_dur / 1000.0 if audio_dur else 0,
            },
        }

    def _extract_segments(self, transcript, use_speakers: bool) -> List[Dict[str, Any]]:
        segments = []

        if use_speakers and hasattr(transcript, "utterances") and transcript.utterances:
            for i, utt in enumerate(transcript.utterances):
                segments.append({
                    "text": utt.text,
                    "start": utt.start / 1000.0,
                    "end": utt.end / 1000.0,
                    "confidence": utt.confidence,
                    "speaker": getattr(utt, "speaker", chr(65 + i % 26)),
                    "segment_id": i,
                })
        elif hasattr(transcript, "words") and transcript.words:
            # group words into ~3.5s chunks
            buf = []
            seg_start = None
            for w in transcript.words:
                if seg_start is None:
                    seg_start = w.start / 1000.0
                buf.append(w.text)
                seg_end = w.end / 1000.0
                if (seg_end - seg_start) > 3.5 or len(buf) >= 7:
                    segments.append({
                        "text": " ".join(buf),
                        "start": seg_start,
                        "end": seg_end,
                        "confidence": w.confidence,
                        "speaker": "A",
                    })
                    buf, seg_start = [], None
            if buf:
                segments.append({
                    "text": " ".join(buf),
                    "start": seg_start,
                    "end": seg_end,
                    "confidence": 0.9,
                    "speaker": "A",
                })
        else:
            dur = getattr(transcript, "audio_duration", 0)
            segments.append({
                "text": transcript.text or "",
                "start": 0.0,
                "end": dur / 1000.0 if dur else 10.0,
                "confidence": getattr(transcript, "confidence", 0.9),
                "speaker": "A",
            })

        return segments

    def _extract_words(self, transcript) -> List[Dict[str, Any]]:
        if not (hasattr(transcript, "words") and transcript.words):
            return []

        words = []
        for i, w in enumerate(transcript.words):
            start_s = w.start / 1000.0
            end_s = w.end / 1000.0
            if end_s <= start_s:
                end_s = start_s + 0.1

            words.append({
                "text": w.text,
                "start": round(start_s, 3),
                "end": round(end_s, 3),
                "confidence": getattr(w, "confidence", 0.9),
                "word_index": i,
                "duration": round(end_s - start_s, 3),
                "speaker": getattr(w, "speaker", "A"),
                "is_punctuated": any(c in w.text for c in ".,!?;:"),
            })
        return words

    # -- premium feature extractors (fail silently) --

    def _attach_highlights(self, t, result):
        try:
            if hasattr(t, "auto_highlights") and t.auto_highlights:
                result["highlights"] = [
                    {"text": h.text, "count": h.count, "rank": h.rank}
                    for h in t.auto_highlights.results
                ]
        except Exception:
            pass

    def _attach_sentiment(self, t, result):
        try:
            if hasattr(t, "sentiment_analysis") and t.sentiment_analysis:
                result["sentiment"] = [
                    {
                        "text": s.text,
                        "sentiment": s.sentiment.value,
                        "confidence": s.confidence,
                        "start": s.start / 1000.0,
                        "end": s.end / 1000.0,
                    }
                    for s in t.sentiment_analysis
                ]
        except Exception:
            pass

    def _attach_entities(self, t, result):
        try:
            if hasattr(t, "entities") and t.entities:
                result["entities"] = [
                    {"text": e.text, "entity_type": e.entity_type.value,
                     "start": e.start / 1000.0, "end": e.end / 1000.0}
                    for e in t.entities
                ]
        except Exception:
            pass

    def _attach_chapters(self, t, result):
        try:
            if hasattr(t, "chapters") and t.chapters:
                result["chapters"] = [
                    {"summary": c.summary, "headline": c.headline,
                     "start": c.start / 1000.0, "end": c.end / 1000.0}
                    for c in t.chapters
                ]
        except Exception:
            pass

    def _attach_categories(self, t, result):
        try:
            if hasattr(t, "iab_categories") and t.iab_categories:
                result["categories"] = {
                    "summary": getattr(t.iab_categories, "summary", {})
                }
        except Exception:
            pass

    def _attach_safety(self, t, result):
        try:
            if hasattr(t, "content_safety_labels") and t.content_safety_labels:
                result["content_safety"] = {
                    "summary": getattr(t.content_safety_labels, "summary", {})
                }
        except Exception:
            pass

    # ------------------------------------------------------------------
    # public utilities
    # ------------------------------------------------------------------

    @staticmethod
    def supported_languages() -> Dict[str, str]:
        return {
            "auto": "Automatyczne wykrywanie",
            "en": "Angielski", "es": "Hiszpański", "fr": "Francuski",
            "de": "Niemiecki", "it": "Włoski", "pt": "Portugalski",
            "nl": "Holenderski", "ja": "Japoński", "zh": "Chiński",
            "ko": "Koreański", "ru": "Rosyjski", "pl": "Polski",
            "uk": "Ukraiński", "tr": "Turecki", "ar": "Arabski",
            "hi": "Hindi", "vi": "Wietnamski", "th": "Tajski",
        }
