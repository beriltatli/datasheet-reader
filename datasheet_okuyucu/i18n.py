"""Arayüz, CLI ve dışa aktarma aynı çeviri dosyasını kullanır."""
import json
from pathlib import Path

STRINGS: dict[str, dict[str, str]] = json.loads(
    (Path(__file__).parent / "static" / "i18n.json").read_text(encoding="utf-8"))
LANGS = tuple(STRINGS)
DEFAULT = "tr"


def strings(lang: str | None) -> dict[str, str]:
    return STRINGS.get(lang or DEFAULT, STRINGS[DEFAULT])
