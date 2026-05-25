"""
Word-level timing structures and alignment logic.

This module handles the mapping between original word timestamps
from AssemblyAI and the translated text. The core problem: translation
changes word count, so we have to redistribute timing proportionally.
"""

import re
import numpy as np
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from ..core.log import setup

log = setup(__name__)


@dataclass
class WordTiming:
    word: str
    start: float
    end: float
    confidence: float = 0.9
    speaker: str = "A"
    word_index: int = 0
    duration: float = 0.0
    is_punctuated: bool = False
    is_estimated: bool = False

    def __post_init__(self):
        if self.duration == 0.0:
            self.duration = self.end - self.start


@dataclass
class Sentence:
    """A group of words forming a display unit."""
    id: int
    words: List[WordTiming]
    start: float
    end: float
    text: str


def extract_word_timings(transcript_data: Dict[str, Any]) -> List[WordTiming]:
    """Pull word-level timestamps from transcript result."""
    raw_words = transcript_data.get("words", [])
    if not raw_words:
        # fallback: estimate from segments
        return _estimate_from_segments(transcript_data.get("segments", []))

    timings = []
    for i, w in enumerate(raw_words):
        start = float(w.get("start", 0))
        end = float(w.get("end", 0))
        if end <= start:
            end = start + 0.1
        timings.append(WordTiming(
            word=w.get("text", "").strip(),
            start=start,
            end=end,
            confidence=float(w.get("confidence", 0.8)),
            speaker=w.get("speaker", "A"),
            word_index=i,
            is_punctuated=any(c in w.get("text", "") for c in ".,!?;:"),
            is_estimated=w.get("estimated", False),
        ))

    log.info("Extracted %d word timings", len(timings))
    return timings


def align_words(
    word_timings: List[WordTiming],
    translated_text: str,
    max_words_per_group: int = 8,
) -> List[Sentence]:
    """
    Create display sentences by mapping translated words onto original timing.

    Strategy: split translated text into sentences, then distribute
    original timing proportionally across translated words in each sentence.
    """
    if not word_timings:
        return []

    translated_sentences = _split_text(translated_text)
    if not translated_sentences:
        return []

    # divide word timings among sentences proportionally
    words_per_sent = max(1, len(word_timings) // len(translated_sentences))
    sentences = []

    for i, sent_text in enumerate(translated_sentences):
        start_idx = i * words_per_sent
        end_idx = len(word_timings) if i == len(translated_sentences) - 1 else (i + 1) * words_per_sent
        if start_idx >= len(word_timings):
            break

        orig_slice = word_timings[start_idx:end_idx]
        if not orig_slice:
            continue

        sent_start = orig_slice[0].start
        sent_end = orig_slice[-1].end
        total_dur = sent_end - sent_start

        # create timings for translated words
        trans_words = re.findall(r"\b\w+\b", sent_text)
        if not trans_words:
            continue

        time_per_word = total_dur / len(trans_words)
        new_words = []
        for j, tw in enumerate(trans_words):
            ws = sent_start + j * time_per_word
            we = ws + time_per_word
            avg_conf = float(np.mean([w.confidence for w in orig_slice]))
            new_words.append(WordTiming(
                word=tw, start=ws, end=we,
                confidence=avg_conf,
                speaker=orig_slice[0].speaker,
                word_index=j,
            ))

        sentences.append(Sentence(
            id=i, words=new_words,
            start=sent_start, end=sent_end,
            text=sent_text.strip(),
        ))

    return sentences


# -- internal --

def _split_text(text: str) -> List[str]:
    parts = re.split(r"[.!?]+", text)
    return [p.strip() for p in parts if p.strip()]


def _estimate_from_segments(segments: List[Dict]) -> List[WordTiming]:
    """Fallback when no word-level data available."""
    timings = []
    idx = 0
    for seg in segments:
        text = seg.get("text", "")
        words = text.split()
        if not words:
            continue
        start = float(seg.get("start", 0))
        end = float(seg.get("end", 0))
        dur = end - start
        per_word = dur / len(words) if words else dur

        for j, w in enumerate(words):
            ws = start + j * per_word
            we = ws + per_word
            timings.append(WordTiming(
                word=w, start=ws, end=we,
                confidence=float(seg.get("confidence", 0.8)),
                speaker=seg.get("speaker", "A"),
                word_index=idx,
                is_estimated=True,
            ))
            idx += 1

    log.info("Estimated %d word timings from %d segments", len(timings), len(segments))
    return timings
