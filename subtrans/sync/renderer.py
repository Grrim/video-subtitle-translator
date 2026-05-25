"""
Smooth subtitle renderer - anti-flicker display modes.

Supports three modes:
- smooth_progressive: words appear in stable groups
- stable_blocks: larger fixed blocks, minimal transitions
- fade_transitions: overlapping groups with fade effect markers
"""

from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from ..core.log import setup

log = setup(__name__)


@dataclass
class RenderConfig:
    min_display: float = 0.3
    overlap: float = 0.1
    fade_ms: float = 50
    stability_threshold: float = 0.2
    max_words_line: int = 8
    font_size: int = 18


class SubtitleRenderer:
    """Renders word-level segments into flicker-free SRT/ASS."""

    def __init__(self, config: Optional[RenderConfig] = None):
        self.cfg = config or RenderConfig()

    def render_srt(self, word_segments: List[Dict], mode: str = "smooth_progressive") -> str:
        dispatch = {
            "smooth_progressive": self._progressive,
            "stable_blocks": self._stable,
            "fade_transitions": self._fade,
        }
        fn = dispatch.get(mode, self._progressive)
        try:
            return fn(word_segments)
        except Exception as e:
            log.error("Render failed (mode=%s): %s, using fallback", mode, e)
            return self._fallback(word_segments)

    def render_ass(self, word_segments: List[Dict]) -> str:
        """High-quality ASS with fade effects."""
        header = f"""[Script Info]
Title: High Quality Subtitles
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{self.cfg.font_size},&Hffffff,&Hffffff,&H000000,&H80000000,1,0,0,0,100,100,0,0,1,2,1,2,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
        lines = [header]
        for seg in word_segments:
            words = seg.get("words", [])
            if not words:
                continue
            for block in self._make_blocks(words):
                text = " ".join(w.get("word", "") for w in block)
                start = block[0].get("start", 0)
                end = max(block[-1].get("end", 0), start + self.cfg.min_display)
                fade = int(self.cfg.fade_ms)
                lines.append(
                    f"Dialogue: 0,{_ass_ts(start)},{_ass_ts(end)},"
                    f"Default,,0,0,0,,{{\\fad({fade},{fade})}}{text}"
                )
        return "\n".join(lines)

    # -- modes --

    def _progressive(self, segments: List[Dict]) -> str:
        srt = []
        idx = 1
        for seg in segments:
            words = seg.get("words", [])
            if not words:
                continue
            for block in self._make_blocks(words):
                text = " ".join(w.get("word", "") for w in block)
                start = block[0].get("start", 0)
                end = block[-1].get("end", 0)
                end = max(end, start + self.cfg.min_display)
                if idx > 1:
                    end += self.cfg.overlap
                srt.append(str(idx))
                srt.append(f"{_srt_ts(start)} --> {_srt_ts(end)}")
                srt.append(text)
                srt.append("")
                idx += 1
        return "\n".join(srt)

    def _stable(self, segments: List[Dict]) -> str:
        srt = []
        idx = 1
        for seg in segments:
            words = seg.get("words", [])
            if not words:
                continue
            for block in self._make_blocks(words, min_size=3, max_size=6):
                text = " ".join(w.get("word", "") for w in block)
                start = block[0].get("start", 0)
                end = block[-1].get("end", 0)
                end = max(end, start + self.cfg.min_display * 2)
                srt.append(str(idx))
                srt.append(f"{_srt_ts(start)} --> {_srt_ts(end)}")
                srt.append(text)
                srt.append("")
                idx += 1
        return "\n".join(srt)

    def _fade(self, segments: List[Dict]) -> str:
        srt = []
        idx = 1
        for seg in segments:
            words = seg.get("words", [])
            if not words:
                continue
            # overlapping groups
            group_size, overlap = 4, 2
            for i in range(0, len(words), group_size - overlap):
                group = words[i:i + group_size]
                if not group:
                    continue
                text = " ".join(w.get("word", "") for w in group)
                start = group[0].get("start", 0) - self.cfg.fade_ms / 1000
                end = group[-1].get("end", 0) + self.cfg.fade_ms / 1000
                srt.append(str(idx))
                srt.append(f"{_srt_ts(max(0, start))} --> {_srt_ts(end)}")
                srt.append(f"<b>{text}</b>")
                srt.append("")
                idx += 1
        return "\n".join(srt)

    def _fallback(self, segments: List[Dict]) -> str:
        srt = []
        idx = 1
        for seg in segments:
            words = seg.get("words", [])
            if not words:
                continue
            text = " ".join(w.get("word", "") for w in words)
            start = words[0].get("start", 0)
            end = words[-1].get("end", 0)
            srt.append(str(idx))
            srt.append(f"{_srt_ts(start)} --> {_srt_ts(end)}")
            srt.append(text)
            srt.append("")
            idx += 1
        return "\n".join(srt)

    # -- helpers --

    def _make_blocks(self, words: List[Dict], min_size=None, max_size=None) -> List[List[Dict]]:
        mx = max_size or self.cfg.max_words_line
        mn = min_size or 2
        blocks = []
        cur = []

        for i, w in enumerate(words):
            cur.append(w)
            at_limit = len(cur) >= mx
            at_end = i == len(words) - 1
            natural = self._is_break(w, words[i + 1] if i + 1 < len(words) else None)

            if at_limit or at_end or natural:
                dur = cur[-1].get("end", 0) - cur[0].get("start", 0)
                if dur >= self.cfg.stability_threshold or len(cur) >= mn:
                    blocks.append(cur[:])
                    cur = []
                elif blocks:
                    blocks[-1].extend(cur)
                    cur = []
                else:
                    blocks.append(cur[:])
                    cur = []

        return blocks

    def _is_break(self, word: Dict, next_word: Optional[Dict]) -> bool:
        if not next_word:
            return True
        text = word.get("word", "")
        if any(c in text for c in ".!?,;:"):
            return True
        gap = next_word.get("start", 0) - word.get("end", 0)
        return gap > 0.3


def _srt_ts(s: float) -> str:
    t = int(s)
    ms = int((s - t) * 1000)
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d},{ms:03d}"


def _ass_ts(s: float) -> str:
    t = int(s)
    cs = int((s - t) * 100)
    return f"{t // 3600}:{(t % 3600) // 60:02d}:{t % 60:02d}.{cs:02d}"
