"""
Backward-compatibility shims.

The old test suite imports from src.services.* and src.components.*
This module re-exports everything under the old names so existing
tests don't break. Will be removed once tests are migrated.
"""

# re-export core services under old names
from ..core.transcriber import Transcriber as TranscriptionService
from ..core.translator import Translator as TranslationService
from ..core.settings import AppSettings as Config
from ..media.ffmpeg_ops import (
    extract_audio,
    burn_subtitles as add_subtitles_to_video,
    probe_video as get_video_info,
    validate_video as validate_video_file,
)
from ..media.formats import SRTWriter, VTTWriter, ASSWriter
from ..sync.timing import WordTiming, Sentence as WordLevelSegment
from ..sync.blocks import StableBlock as StabilizedBlock

__all__ = [
    "TranscriptionService",
    "TranslationService",
    "Config",
    "extract_audio",
    "add_subtitles_to_video",
    "get_video_info",
    "validate_video_file",
    "SRTWriter",
    "VTTWriter",
    "ASSWriter",
    "WordTiming",
    "WordLevelSegment",
    "StabilizedBlock",
]
