"""
Utterance-based segmentation.

Splits transcript into natural speech units based on pauses.
AssemblyAI already provides utterances when speaker_labels is on,
but we also handle the case where we need to derive them from
raw segments + word timings.
"""

from dataclasses import dataclass
from typing import List, Dict, Any, Optional
import statistics

from ..core.log import setup

log = setup(__name__)

# pause thresholds (seconds)
MIN_PAUSE = 0.3
NATURAL_BREAK = 0.5


@dataclass
class Utterance:
    text: str
    start: float
    end: float
    confidence: float
    speaker: str
    words: List[Dict]
    pause_before: float = 0.0
    pause_after: float = 0.0
    is_natural_break: bool = True
    segment_id: int = 0


def segment_utterances(transcript_data: Dict[str, Any]) -> List[Utterance]:
    """
    Build utterance list from transcript data.
    Prefers AssemblyAI utterances if available, otherwise derives from segments.
    """
    if "utterances" in transcript_data and transcript_data["utterances"]:
        utts = _from_assemblyai(transcript_data["utterances"])
    else:
        utts = _from_segments(transcript_data)

    utts = _compute_pauses(utts)
    utts = _optimize(utts)

    quality = _quality_score(utts)
    log.info("Utterance segmentation: %d units, quality=%.0f%%", len(utts), quality * 100)
    return utts


def pause_stats(utterances: List[Utterance]) -> Dict[str, Any]:
    """Compute pause statistics for display."""
    pauses = [u.pause_before for u in utterances if u.pause_before > 0]
    if not pauses:
        return {}
    return {
        "total_pauses": len(pauses),
        "average_pause": statistics.mean(pauses),
        "median_pause": statistics.median(pauses),
        "min_pause": min(pauses),
        "max_pause": max(pauses),
        "total_pause_time": sum(pauses),
        "pauses_over_1s": sum(1 for p in pauses if p > 1.0),
    }


# -- builders --

def _from_assemblyai(raw: List[Dict]) -> List[Utterance]:
    utts = []
    for i, item in enumerate(raw):
        # AssemblyAI returns ms
        start = item.get("start", 0) / 1000.0
        end = item.get("end", 0) / 1000.0
        words = []
        for w in item.get("words", []):
            words.append({
                "text": w.get("text", ""),
                "start": w.get("start", 0) / 1000.0,
                "end": w.get("end", 0) / 1000.0,
                "confidence": w.get("confidence", 0.8),
            })
        utts.append(Utterance(
            text=item.get("text", ""),
            start=start, end=end,
            confidence=item.get("confidence", 0.8),
            speaker=item.get("speaker", "A"),
            words=words,
            segment_id=i,
        ))
    return utts


def _from_segments(transcript_data: Dict) -> List[Utterance]:
    segments = transcript_data.get("segments", [])
    all_words = transcript_data.get("words", [])
    utts = []

    for i, seg in enumerate(segments):
        seg_start = seg.get("start", 0)
        seg_end = seg.get("end", 0)

        # find words belonging to this segment
        seg_words = [
            w for w in all_words
            if w.get("start", 0) >= seg_start - 0.1
            and w.get("end", 0) <= seg_end + 0.1
        ]

        text = seg.get("text", "").strip()
        is_break = text.endswith((".", "!", "?", ";"))

        # also check gap to next segment
        if not is_break and i < len(segments) - 1:
            gap = segments[i + 1].get("start", 0) - seg_end
            is_break = gap >= NATURAL_BREAK

        utts.append(Utterance(
            text=text,
            start=seg_start, end=seg_end,
            confidence=seg.get("confidence", 0.8),
            speaker=seg.get("speaker", "A"),
            words=seg_words,
            is_natural_break=is_break,
            segment_id=i,
        ))

    return utts


def _compute_pauses(utts: List[Utterance]) -> List[Utterance]:
    for i in range(1, len(utts)):
        gap = utts[i].start - utts[i - 1].end
        utts[i].pause_before = max(0, gap)
        utts[i - 1].pause_after = max(0, gap)
    return utts


def _optimize(utts: List[Utterance]) -> List[Utterance]:
    """Merge very short utterances, split very long ones."""
    result = []
    for utt in utts:
        dur = utt.end - utt.start

        # merge short utterances with previous
        if dur < 0.5 and result and result[-1].speaker == utt.speaker and utt.pause_before < 1.0:
            prev = result[-1]
            prev.text = prev.text + " " + utt.text
            prev.end = utt.end
            prev.words = prev.words + utt.words
            prev.pause_after = utt.pause_after
            prev.confidence = (prev.confidence + utt.confidence) / 2
            continue

        # split long utterances
        if dur > 10.0 and utt.words:
            result.extend(_split_long(utt))
        else:
            result.append(utt)

    return result


def _split_long(utt: Utterance) -> List[Utterance]:
    """Split utterance longer than 10s at natural points."""
    target = 5.0
    parts = []
    cur_words = []
    cur_start = utt.start

    for w in utt.words:
        cur_words.append(w)
        w_end = w.get("end", utt.end)

        if w_end - cur_start >= target:
            # check if it's a reasonable split point
            w_text = w.get("text", "")
            if any(c in w_text for c in ",;:") or w_end - cur_start >= target * 1.5:
                text = " ".join(x.get("text", "") for x in cur_words)
                parts.append(Utterance(
                    text=text, start=cur_start, end=w_end,
                    confidence=utt.confidence, speaker=utt.speaker,
                    words=cur_words[:], is_natural_break=False,
                    segment_id=utt.segment_id,
                ))
                cur_words = []
                cur_start = w_end

    if cur_words:
        text = " ".join(x.get("text", "") for x in cur_words)
        parts.append(Utterance(
            text=text, start=cur_start, end=utt.end,
            confidence=utt.confidence, speaker=utt.speaker,
            words=cur_words, is_natural_break=utt.is_natural_break,
            segment_id=utt.segment_id,
        ))

    return parts if parts else [utt]


def _quality_score(utts: List[Utterance]) -> float:
    if not utts:
        return 0.0
    scores = []
    # duration reasonableness
    good_dur = sum(1 for u in utts if 1.0 <= (u.end - u.start) <= 8.0)
    scores.append(good_dur / len(utts))
    # natural breaks
    scores.append(sum(1 for u in utts if u.is_natural_break) / len(utts))
    # confidence
    scores.append(sum(u.confidence for u in utts) / len(utts))
    return sum(scores) / len(scores)
