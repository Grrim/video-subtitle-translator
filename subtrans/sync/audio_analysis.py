"""
Audio feature analysis for sync correction.

Uses librosa for feature extraction and scipy for cross-correlation.
Falls back gracefully if librosa isn't available (it's heavy).
"""

import os
import numpy as np
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple, Optional

from ..core.log import setup

log = setup(__name__)


@dataclass
class SyncResult:
    offset_seconds: float
    confidence: float
    method: str
    segments_adjusted: int


@dataclass
class AudioProfile:
    energy: np.ndarray
    centroids: np.ndarray
    zcr: np.ndarray
    tempo: float
    beats: np.ndarray
    sr: int


def analyze_audio(path: str) -> Optional[AudioProfile]:
    """Extract audio features. Returns None if librosa unavailable or file missing."""
    if not os.path.exists(path):
        log.warning("Audio file not found: %s", path)
        return None

    try:
        import librosa
    except ImportError:
        log.warning("librosa not installed - skipping audio analysis")
        return None

    try:
        y, sr = librosa.load(path, sr=22050, duration=60)
        if len(y) == 0:
            return None

        hop = min(512, len(y) // 4)
        frame_len = min(2048, len(y))

        energy = librosa.feature.rms(y=y, frame_length=frame_len, hop_length=hop)[0]
        centroids = librosa.feature.spectral_centroid(y=y, sr=sr, hop_length=hop)[0]
        zcr = librosa.feature.zero_crossing_rate(y, frame_length=frame_len, hop_length=hop)[0]

        try:
            tempo, beats = librosa.beat.beat_track(y=y, sr=sr, hop_length=hop)
        except Exception:
            tempo, beats = 120.0, np.array([])

        return AudioProfile(
            energy=energy, centroids=centroids, zcr=zcr,
            tempo=float(tempo), beats=beats, sr=sr,
        )
    except Exception as e:
        log.error("Audio analysis failed: %s", e)
        return None


def compute_sync_offset(
    profile: Optional[AudioProfile],
    segments: List[Dict[str, Any]],
    hop_length: int = 512,
) -> SyncResult:
    """
    Compute optimal time offset between audio and transcript segments.
    Tries multiple methods, returns best result.
    """
    if profile is None or not segments:
        return SyncResult(0.0, 0.0, "none", 0)

    # method 1: energy cross-correlation
    offset, conf = _energy_correlation(profile, segments, hop_length)
    method = "energy_xcorr"

    # method 2: onset alignment (if energy method is weak)
    if conf < 0.4:
        o2, c2 = _onset_alignment(profile, segments, hop_length)
        if c2 > conf:
            offset, conf, method = o2, c2, "onset_align"

    # method 3: simple heuristic
    if conf < 0.3:
        o3, c3 = _simple_heuristic(segments)
        if c3 > conf:
            offset, conf, method = o3, c3, "heuristic"

    log.info("Sync offset: %.2fs (confidence=%.2f, method=%s)", offset, conf, method)
    return SyncResult(offset, conf, method, len(segments))


def apply_offset(segments: List[Dict], result: SyncResult) -> List[Dict]:
    """Apply sync correction to segments. Skips if confidence too low."""
    if result.confidence < 0.3:
        return segments

    # scale offset by confidence when it's borderline
    effective_offset = result.offset_seconds
    if result.confidence < 0.6:
        effective_offset *= result.confidence

    corrected = []
    for i, seg in enumerate(segments):
        s = seg.copy()
        # adaptive: reduce correction for edge segments
        factor = 0.7 if (i == 0 or i == len(segments) - 1) else 1.0
        adj = effective_offset * factor

        s["start"] = max(0.0, seg["start"] + adj)
        s["end"] = max(s["start"] + 0.1, seg["end"] + adj)
        s["sync_corrected"] = True
        corrected.append(s)

    # fix any overlaps introduced
    for i in range(1, len(corrected)):
        if corrected[i]["start"] < corrected[i - 1]["end"]:
            corrected[i]["start"] = corrected[i - 1]["end"] + 0.1
            if corrected[i]["end"] <= corrected[i]["start"]:
                corrected[i]["end"] = corrected[i]["start"] + 0.5

    return corrected


# -- internal methods --

def _energy_correlation(
    profile: AudioProfile, segments: List[Dict], hop: int
) -> Tuple[float, float]:
    try:
        import librosa
        from scipy.signal import correlate

        max_time = max(s["end"] for s in segments) + 2.0
        res = 0.1  # 100ms bins
        bins = np.arange(0, max_time, res)

        # transcript activity signal
        activity = np.zeros(len(bins))
        for seg in segments:
            si = int(seg["start"] / res)
            ei = int(seg["end"] / res)
            if si < len(activity) and ei <= len(activity):
                activity[si:ei] = 1.0

        # interpolate energy to same grid
        times = librosa.frames_to_time(
            np.arange(len(profile.energy)), sr=profile.sr, hop_length=hop
        )
        interp_energy = np.interp(bins, times, profile.energy)

        # normalize
        interp_energy = (interp_energy - interp_energy.mean()) / (interp_energy.std() + 1e-8)
        activity = (activity - activity.mean()) / (activity.std() + 1e-8)

        corr = correlate(interp_energy, activity, mode="full")
        peak_idx = np.argmax(corr)
        offset_bins = peak_idx - (len(activity) - 1)
        offset_s = float(np.clip(offset_bins * res, -10.0, 10.0))

        confidence = float(np.clip(corr[peak_idx] / len(activity), 0.0, 1.0))
        return offset_s, confidence
    except Exception as e:
        log.warning("Energy correlation failed: %s", e)
        return 0.0, 0.0


def _onset_alignment(
    profile: AudioProfile, segments: List[Dict], hop: int
) -> Tuple[float, float]:
    try:
        import librosa
        from scipy.signal import find_peaks

        # detect energy onsets
        diff = np.diff(profile.energy)
        diff = np.maximum(diff, 0)
        threshold = diff.mean() + 1.5 * diff.std()
        peaks, _ = find_peaks(diff, height=threshold, distance=10)
        audio_onsets = librosa.frames_to_time(peaks, sr=profile.sr, hop_length=hop)

        transcript_onsets = np.array([s["start"] for s in segments])

        if len(audio_onsets) < 2 or len(transcript_onsets) < 2:
            return 0.0, 0.0

        best_offset, best_score = 0.0, 0.0
        for offset in np.arange(-10.0, 10.0, 0.05):
            shifted = transcript_onsets + offset
            score = 0.0
            for t in shifted:
                dists = np.abs(audio_onsets - t)
                min_d = dists.min()
                if min_d <= 0.3:
                    score += 1.0 - min_d / 0.3
            score /= len(transcript_onsets)
            if score > best_score:
                best_score, best_offset = score, offset

        return float(best_offset), min(float(best_score), 1.0)
    except Exception as e:
        log.warning("Onset alignment failed: %s", e)
        return 0.0, 0.0


def _simple_heuristic(segments: List[Dict]) -> Tuple[float, float]:
    """Last resort: if first segment starts very early, add small offset."""
    if not segments:
        return 0.0, 0.0
    first_start = segments[0].get("start", 0)
    if first_start < 0.5:
        return 0.3, 0.4
    return 0.0, 0.5
