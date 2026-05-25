"""
Subtitle format writers (SRT, VTT, ASS).

The ASS writer was added much later when we needed fade effects.
It's more complex than it needs to be but it works.
"""

import re
from typing import List, Dict, Any
from datetime import timedelta


def _ts_srt(seconds: float) -> str:
    """HH:MM:SS,mmm"""
    t = int(seconds)
    ms = int((seconds - t) * 1000)
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d},{ms:03d}"


def _ts_vtt(seconds: float) -> str:
    """HH:MM:SS.mmm"""
    t = int(seconds)
    ms = int((seconds - t) * 1000)
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}.{ms:03d}"


def _ts_ass(seconds: float) -> str:
    """H:MM:SS.cc"""
    t = int(seconds)
    cs = int((seconds - t) * 100)
    return f"{t // 3600}:{(t % 3600) // 60:02d}:{t % 60:02d}.{cs:02d}"


class SRTWriter:
    """Generate SRT subtitle content from segments."""

    def write(self, segments: List[Dict[str, Any]]) -> str:
        lines = []
        for idx, seg in enumerate(segments, 1):
            lines.append(str(idx))
            lines.append(f"{_ts_srt(seg['start'])} --> {_ts_srt(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines)


class VTTWriter:
    def write(self, segments: List[Dict[str, Any]]) -> str:
        lines = ["WEBVTT", ""]
        for seg in segments:
            lines.append(f"{_ts_vtt(seg['start'])} --> {_ts_vtt(seg['end'])}")
            lines.append(seg["text"])
            lines.append("")
        return "\n".join(lines)


class ASSWriter:
    """ASS format with optional fade effects."""

    def __init__(self, font_size=16, outline=2, shadow=1):
        self._font_size = font_size
        self._outline = outline
        self._shadow = shadow

    def write(self, segments: List[Dict[str, Any]], fade_ms: int = 0) -> str:
        header = f"""[Script Info]
Title: Generated Subtitles
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{self._font_size},&Hffffff,&Hffffff,&H000000,&H80000000,1,0,0,0,100,100,0,0,1,{self._outline},{self._shadow},2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        lines = [header]
        for seg in segments:
            text = seg["text"]
            if fade_ms > 0:
                text = f"{{\\fad({fade_ms},{fade_ms})}}{text}"
            lines.append(
                f"Dialogue: 0,{_ts_ass(seg['start'])},{_ts_ass(seg['end'])},"
                f"Default,,0,0,0,,{text}"
            )
        return "\n".join(lines)


# -- helpers for building segments from raw transcript + translation --

def align_translation(segments: List[Dict], translated_text: str, max_line=42) -> List[Dict[str, Any]]:
    """
    Map translated text back onto original segment timings.
    This is inherently imperfect - translation changes sentence count.
    """
    sentences = _split_sentences(translated_text)

    if len(sentences) != len(segments):
        # fallback: redistribute words evenly
        sentences = _redistribute(translated_text, len(segments))

    aligned = []
    for i, seg in enumerate(segments):
        if i >= len(sentences):
            break
        text = sentences[i].strip()
        start = seg.get("start", 0)
        end = seg.get("end", 0)

        # enforce minimum display time
        if (end - start) < 1.5:
            if i < len(segments) - 1:
                max_end = segments[i + 1].get("start", end + 2) - 0.3
                end = min(start + 1.5, max_end)
            else:
                end = start + 1.5

        aligned.append({"start": start, "end": end, "text": text})

    # split long lines into multiple entries
    return _split_long(aligned, max_line)


def _split_sentences(text: str) -> List[str]:
    parts = re.split(r"[.!?]+\s+", text)
    return [s.strip() for s in parts if s.strip()]


def _redistribute(text: str, n: int) -> List[str]:
    words = text.split()
    per = max(1, len(words) // n)
    out = []
    for i in range(n):
        start = i * per
        end = len(words) if i == n - 1 else (i + 1) * per
        out.append(" ".join(words[start:end]))
    return out


def _split_long(segments: List[Dict], max_chars: int) -> List[Dict]:
    result = []
    for seg in segments:
        if len(seg["text"]) <= max_chars:
            result.append(seg)
            continue
        # wrap text
        words = seg["text"].split()
        lines, cur, cur_len = [], [], 0
        for w in words:
            if cur_len + len(w) + len(cur) > max_chars and cur:
                lines.append(" ".join(cur))
                cur, cur_len = [w], len(w)
            else:
                cur.append(w)
                cur_len += len(w)
        if cur:
            lines.append(" ".join(cur))

        dur = seg["end"] - seg["start"]
        per_line = dur / len(lines)
        for j, line in enumerate(lines):
            result.append({
                "start": seg["start"] + j * per_line,
                "end": seg["start"] + (j + 1) * per_line,
                "text": line,
            })
    return result
