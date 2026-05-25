"""
DeepL translation service.

The quality estimation stuff was added later for the thesis metrics
chapter - it's rough but gives a ballpark number.
"""

import time
from typing import Dict, Any, List, Optional

import deepl

from .log import setup

log = setup(__name__)

# languages that support formality in DeepL
_FORMALITY_LANGS = frozenset(["DE", "FR", "IT", "ES", "NL", "PL", "PT", "PT-BR", "RU"])


class Translator:
    def __init__(self, api_key: str):
        if not api_key:
            raise ValueError("DeepL API key required")
        self._client = deepl.Translator(api_key)
        self._stats_times: List[float] = []

    def translate(
        self,
        text: str,
        target_lang: str,
        source_lang: Optional[str] = None,
        formality: str = "default",
    ) -> str:
        """Translate a block of text. Raises on failure."""
        t0 = time.time()

        # remap short codes
        mapped = {"EN": "EN-US", "PT": "PT-PT", "ZH": "ZH-HANS"}.get(
            target_lang.upper(), target_lang.upper()
        )

        kwargs: Dict[str, Any] = {
            "target_lang": mapped,
            "preserve_formatting": True,
        }
        if source_lang:
            kwargs["source_lang"] = source_lang
        if formality != "default" and target_lang.upper() in _FORMALITY_LANGS:
            kwargs["formality"] = formality

        result = self._client.translate_text(text, **kwargs)
        elapsed = time.time() - t0
        self._stats_times.append(elapsed)

        log.info(
            "Translated %d→%d chars (%s) in %.1fs",
            len(text), len(result.text), result.detected_source_lang, elapsed,
        )
        return result.text

    def translate_segments(
        self,
        segments: List[Dict[str, Any]],
        target_lang: str,
        source_lang: Optional[str] = None,
        formality: str = "default",
    ) -> List[Dict[str, Any]]:
        """Translate a list of segments, preserving timing metadata."""
        out = []
        failed = []

        for i, seg in enumerate(segments):
            if "text" not in seg:
                continue
            try:
                translated = self.translate(
                    seg["text"], target_lang,
                    source_lang=source_lang, formality=formality,
                )
                entry = seg.copy()
                entry["text"] = translated
                entry["original_text"] = seg["text"]
                out.append(entry)
            except Exception as exc:
                log.warning("Segment %d translation failed: %s", i, exc)
                failed.append(i)
                entry = seg.copy()
                entry["translation_failed"] = True
                out.append(entry)

            # don't hammer the API
            if i < len(segments) - 1:
                time.sleep(0.1)

        if failed:
            log.warning("Failed segments: %s", failed)
        return out

    # -- informational --

    def usage(self) -> Dict[str, Any]:
        try:
            u = self._client.get_usage()
            return {
                "char_count": u.character.count,
                "char_limit": u.character.limit,
                "pct_used": (u.character.count / u.character.limit * 100)
                if u.character.limit
                else 0,
            }
        except Exception as e:
            log.error("Usage fetch failed: %s", e)
            return {}

    def available_targets(self) -> Dict[str, str]:
        """Return target languages as {code: name}. Falls back to hardcoded list."""
        try:
            langs = self._client.get_target_languages()
            return {lang.code: lang.name for lang in langs}
        except Exception:
            return {"PL": "Polish", "EN-US": "English", "DE": "German",
                    "FR": "French", "ES": "Spanish"}

    def check_connection(self) -> bool:
        try:
            self._client.get_usage()
            return True
        except Exception:
            return False
