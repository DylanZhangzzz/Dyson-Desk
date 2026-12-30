"""One display language per process, independent of accounts and lamp settings."""

from PySide6.QtCore import QSettings

# Preserve the existing Python modules' language for direct library callers.
# Both application entry points load the user's choice, defaulting to English.
_language = "zh"


def language():
    return _language


def tr(chinese: str, english: str) -> str:
    return english if _language == "en" else chinese


def load_language():
    global _language
    saved = QSettings("DeskLightTray", "Interface").value("language", "en")
    _language = "zh" if saved == "zh" else "en"


def save_language(code):
    global _language
    if code not in ("en", "zh"):
        raise ValueError("Unsupported display language")
    settings = QSettings("DeskLightTray", "Interface")
    settings.setValue("language", code)
    settings.sync()
    _language = code
    return settings.status() == QSettings.Status.NoError
