"""
Application settings / env loading.

Historically this was a much simpler file, but we kept adding
language mappings and config knobs over time.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# load .env from project root
_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
load_dotenv(_env_path)


class AppSettings:
    """Central config. Instantiate wherever needed - it just reads env vars."""

    # API keys
    assemblyai_key: str = os.getenv("ASSEMBLYAI_API_KEY", "")
    deepl_key: str = os.getenv("DEEPL_API_KEY", "")

    # limits
    max_upload_mb: int = int(os.getenv("MAX_FILE_SIZE_MB", "500"))
    debug: bool = os.getenv("DEBUG", "").lower() in ("1", "true", "yes")

    VIDEO_EXTENSIONS = (
        "mp4", "avi", "mov", "mkv", "wmv", "flv", "webm",
        "m4v", "3gp", "ogv", "ts", "mts", "m2ts",
    )

    # DeepL target language codes that need remapping
    _DEEPL_REMAP = {
        "EN": "EN-US",
        "PT": "PT-PT",
        "ZH": "ZH-HANS",
    }

    # kept as a class-level dict so UI can iterate
    LANGUAGES = {
        "PL": "Polski", "EN": "English", "DE": "Deutsch",
        "FR": "Français", "ES": "Español", "IT": "Italiano",
        "PT": "Português", "RU": "Русский", "JA": "日本語",
        "ZH": "中文", "NL": "Nederlands", "SV": "Svenska",
        "DA": "Dansk", "FI": "Suomi", "CS": "Čeština",
        "SK": "Slovenčina", "HU": "Magyar", "RO": "Română",
        "EL": "Ελληνικά", "TR": "Türkçe", "UK": "Українська",
        "KO": "한국어", "AR": "العربية", "BG": "Български",
        "ET": "Eesti", "LV": "Latviešu", "LT": "Lietuvių",
        "SL": "Slovenščina", "ID": "Bahasa Indonesia",
        "NB": "Norsk (Bokmål)",
    }

    @classmethod
    def deepl_lang(cls, code: str) -> str:
        return cls._DEEPL_REMAP.get(code.upper(), code.upper())

    @classmethod
    def is_ready(cls) -> bool:
        return bool(cls.assemblyai_key and cls.deepl_key)

    @classmethod
    def missing_keys(cls):
        out = []
        if not cls.assemblyai_key:
            out.append("ASSEMBLYAI_API_KEY")
        if not cls.deepl_key:
            out.append("DEEPL_API_KEY")
        return out
