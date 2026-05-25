"""
Block stabilization for subtitle display.

The idea: group words into fixed-size blocks (default 38 words)
with slight overlap between blocks to avoid jarring transitions.
This was inspired by how YouTube's auto-captions work internally.

TODO: the block size should probably be configurable per-language
      since some languages are more verbose than others.
"""

import numpy as np
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from .timing import WordTiming
from ..core.log import setup

log = setup(__name__)

BLOCK_SIZE = 38
MIN_GAP_MS = 20  # ms between words
MIN_DISPLAY_MS = 400  # minimum word display time
OVERLAP_MS = 100  # overlap between adjacent blocks


@dataclass
class StableBlock:
    block_id: int
    words: List[WordTiming]
    start: float
    end: float
    display_start: float
    display_end: float
    speaker: str
    confidence: float
    word_count: int = field(init=False)

    def __post_init__(self):
        self.word_count = len(self.words)


def stabilize_blocks(
    words: List[WordTiming],
    block_size: int = BLOCK_SIZE,
    audio_path: Optional[str] = None,
) -> List[StableBlock]:
    """
    Full post-processing pipeline:
    1. Fix overlapping words
    2. Enforce minimum gaps (20ms)
    3. Enforce minimum display duration (400ms)
    4. Group into stable blocks with overlap
    """
    if not words:
        return []

    log.info("Stabilizing %d words into blocks of %d", len(words), block_size)

    words = _fix_overlaps(words)
    words = _enforce_gaps(words)
    words = _enforce_min_display(words)

    blocks = _create_blocks(words, block_size)
    log.info("Created %d stable blocks", len(blocks))
    return blocks


def _fix_overlaps(words: List[WordTiming]) -> List[WordTiming]:
    """Resolve overlapping word timings."""
    if len(words) <= 1:
        return words

    fixed = []
    n_fixed = 0

    for i, w in enumerate(words):
        cur = WordTiming(
            word=w.word, start=w.start, end=w.end,
            confidence=w.confidence, speaker=w.speaker,
            word_index=w.word_index, is_punctuated=w.is_punctuated,
            is_estimated=w.is_estimated,
        )

        if i > 0:
            prev = fixed[-1]
            if cur.start < prev.end:
                overlap = prev.end - cur.start
                if overlap <= 0.05:
                    cur.start = prev.end + MIN_GAP_MS / 1000
                elif overlap <= 0.2:
                    split = overlap / 2
                    prev.end -= split
                    cur.start = prev.end + MIN_GAP_MS / 1000
                    fixed[-1] = prev
                else:
                    # large overlap - proportional fix
                    total = cur.end - prev.start
                    ratio = (prev.end - prev.start) / total if total > 0 else 0.5
                    prev.end = prev.start + total * ratio
                    cur.start = prev.end + MIN_GAP_MS / 1000
                    fixed[-1] = prev

                cur.duration = cur.end - cur.start
                n_fixed += 1

        fixed.append(cur)

    if n_fixed:
        log.info("Fixed %d overlapping words", n_fixed)
    return fixed


def _enforce_gaps(words: List[WordTiming]) -> List[WordTiming]:
    """Ensure minimum gap between consecutive words."""
    min_gap = MIN_GAP_MS / 1000
    result = []
    adjusted = 0

    for i, w in enumerate(words):
        cur = WordTiming(
            word=w.word, start=w.start, end=w.end,
            confidence=w.confidence, speaker=w.speaker,
            word_index=w.word_index, is_punctuated=w.is_punctuated,
            is_estimated=w.is_estimated,
        )

        if i > 0:
            prev = result[-1]
            gap = cur.start - prev.end
            if gap < min_gap:
                orig_dur = w.end - w.start
                cur.start = prev.end + min_gap
                cur.end = cur.start + orig_dur
                cur.duration = orig_dur
                adjusted += 1

        result.append(cur)

    return result


def _enforce_min_display(words: List[WordTiming]) -> List[WordTiming]:
    """Extend short words to minimum display duration."""
    min_dur = MIN_DISPLAY_MS / 1000
    extended = 0

    for w in words:
        actual_dur = w.end - w.start
        if actual_dur < min_dur:
            # punctuated words get extra time
            target = min_dur * 1.5 if w.is_punctuated else min_dur
            w.end = w.start + target
            w.duration = target
            extended += 1

    if extended:
        log.info("Extended %d words to min display duration", extended)
    return words


def _create_blocks(words: List[WordTiming], size: int) -> List[StableBlock]:
    """Group words into blocks with overlap."""
    overlap_s = OVERLAP_MS / 1000
    blocks = []

    for i in range(0, len(words), size):
        chunk = words[i:i + size]
        if not chunk:
            continue

        bstart = chunk[0].start
        bend = chunk[-1].end

        # display timing includes overlap
        dstart = bstart
        dend = bend

        if blocks:
            prev = blocks[-1]
            dstart = max(bstart - overlap_s, prev.display_start)
            prev.display_end = min(prev.display_end + overlap_s, bstart + overlap_s)

        if i + size < len(words):
            dend += overlap_s

        # dominant speaker
        speakers = [w.speaker for w in chunk]
        dom_speaker = max(set(speakers), key=speakers.count)
        avg_conf = float(np.mean([w.confidence for w in chunk]))

        blocks.append(StableBlock(
            block_id=len(blocks),
            words=chunk,
            start=bstart, end=bend,
            display_start=dstart, display_end=dend,
            speaker=dom_speaker,
            confidence=avg_conf,
        ))

    return blocks


def blocks_to_srt(blocks: List[StableBlock]) -> str:
    """Convert stabilized blocks to SRT format."""
    lines = []
    for i, blk in enumerate(blocks, 1):
        lines.append(str(i))
        lines.append(f"{_fmt(blk.display_start)} --> {_fmt(blk.display_end)}")
        text = " ".join(w.word for w in blk.words)
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def _fmt(seconds: float) -> str:
    t = int(seconds)
    ms = int((seconds - t) * 1000)
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d},{ms:03d}"
