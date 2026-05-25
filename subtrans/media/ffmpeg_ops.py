"""
FFmpeg operations - audio extraction, subtitle burning, probing.

We use the ffmpeg-python bindings for most things, but shell out
to ffprobe directly for duration checks (the binding's probe()
is flaky on some Windows installs).
"""

import os
import subprocess
import json
import tempfile
from pathlib import Path
from typing import Dict, Any, Optional

import ffmpeg

from ..core.log import setup

log = setup(__name__)

_TMP = tempfile.gettempdir()


def probe_video(path: str) -> Dict[str, Any]:
    """Get video metadata. Returns empty dict on failure."""
    try:
        data = ffmpeg.probe(path)
        vs = next(
            (s for s in data["streams"] if s["codec_type"] == "video"), None
        )
        if not vs:
            return {}

        dur = float(data["format"]["duration"])
        h, m, s = int(dur // 3600), int((dur % 3600) // 60), int(dur % 60)

        return {
            "duration": f"{h:02d}:{m:02d}:{s:02d}",
            "duration_seconds": dur,
            "resolution": f"{vs['width']}x{vs['height']}",
            "fps": eval(vs["r_frame_rate"]),
            "codec": vs["codec_name"],
            "bitrate": data["format"].get("bit_rate", "N/A"),
        }
    except Exception as e:
        log.error("probe_video failed: %s", e)
        return {}


def get_duration(path: str) -> float:
    """Get media duration in seconds via ffprobe CLI."""
    try:
        cmd = [
            "ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_format", path,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return float(json.loads(r.stdout)["format"]["duration"])
    except Exception as e:
        log.warning("get_duration failed for %s: %s", path, e)
    return 0.0


def extract_audio(video_path: str, output_format: str = "wav") -> str:
    """
    Extract audio track from video.
    Returns path to the extracted audio file (16kHz mono, optimal for ASR).
    """
    stem = Path(video_path).stem
    audio_path = os.path.join(_TMP, f"audio_{stem}.{output_format}")

    if os.path.exists(audio_path):
        os.remove(audio_path)

    (
        ffmpeg.input(video_path)
        .output(audio_path, acodec="pcm_s16le", ac=1, ar=16000)
        .overwrite_output()
        .run(quiet=True)
    )

    log.info("Audio extracted → %s", audio_path)
    return audio_path


def burn_subtitles(
    video_path: str,
    subtitle_content: str,
    sub_format: str = "srt",
) -> str:
    """
    Burn subtitles into video. Returns path to output file.
    Writes subtitle content to a temp file, then uses ffmpeg subtitles filter.
    """
    stem = Path(video_path).stem
    sub_path = os.path.join(_TMP, f"subs_{stem}.{sub_format.lower()}")
    out_path = os.path.join(_TMP, f"out_{stem}.mp4")

    with open(sub_path, "w", encoding="utf-8") as f:
        f.write(subtitle_content)

    if os.path.exists(out_path):
        os.remove(out_path)

    # escape path for the subtitles filter
    escaped = sub_path.replace("\\", "\\\\").replace(":", "\\:")
    vf = (
        f"subtitles='{escaped}'"
        ":force_style='FontSize=16,PrimaryColour=&Hffffff,"
        "OutlineColour=&H000000,Outline=1'"
    )

    try:
        (
            ffmpeg.input(video_path)
            .output(out_path, vf=vf, vcodec="libx264", acodec="copy", preset="fast")
            .overwrite_output()
            .run(capture_stdout=True, capture_stderr=True)
        )
    except ffmpeg.Error as e:
        stderr = e.stderr.decode() if e.stderr else str(e)
        log.error("FFmpeg subtitle burn failed: %s", stderr)
        raise RuntimeError(f"FFmpeg error: {stderr}")
    finally:
        # clean up temp subtitle file
        try:
            os.remove(sub_path)
        except OSError:
            pass

    log.info("Video with subtitles → %s", out_path)
    return out_path


def validate_video(path: str) -> bool:
    """Check if file is a valid video."""
    try:
        data = ffmpeg.probe(path)
        return any(s["codec_type"] == "video" for s in data["streams"])
    except Exception:
        return False
