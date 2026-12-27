"""Everything shown or delivered is in English, whatever the language of Windows."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SOURCES = [
    ("app/src", ("*.ts", "*.tsx")),
    ("app/src/i18n/locales/en", ("*.json",)),
    ("tauri/src", ("*.ts", "*.tsx")),
    ("tauri/src-tauri/src", ("*.rs",)),
    ("tauri/src-tauri/nsis", ("*.nsh",)),
    ("backend", ("*.py",)),
    ("scripts", ("build_windows.py",)),
]
SKIP = re.compile(r"(^|/)(tests|node_modules|dist|build|venv|__pycache__)/|\.test\.ts$")
FRENCH = re.compile(
    r"[éèêëàâçùûîïôœÉÈÀÇ]|\b(une|des|avec|pour|dans|aucun|aucune|cette|votre|fichier|dossier|disque|moteur|"
    r"pas|assez|clique|ferme|choisir|erreur|introuvable|neutre|calme|enerve|rire|synthese)\b",
    re.IGNORECASE,
)
# What older files and older projects said, still read on purpose.
ACCEPTED_INPUT = "reads older French files"
# Not French: ranges of letters, language names in their own writing, sentence splitting.
ALLOWED = ("À-ÿ", "Français", "français", "\\u0300")


def test_nothing_shown_or_delivered_is_in_french():
    found = []
    for folder, patterns in SOURCES:
        for pattern in patterns:
            for path in (ROOT / folder).rglob(pattern):
                name = path.relative_to(ROOT).as_posix()
                if SKIP.search(name) or name.endswith("constants/languages.ts"):
                    continue
                for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    if FRENCH.search(line) and ACCEPTED_INPUT not in line and not any(a in line for a in ALLOWED):
                        found.append(f"{name}:{number}: {line.strip()[:100]}")
    assert not found, "\n".join(found)


def test_english_is_the_only_interface_language():
    assert not (ROOT / "app/src/i18n/locales/fr").exists()
    assert not (ROOT / "tauri/src-tauri/nsis/French.nsh").exists()
    nsis = json.loads((ROOT / "tauri/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["bundle"]["windows"]["nsis"]
    assert nsis["languages"] == ["English"]
    setup = (ROOT / "app/src/i18n/index.ts").read_text(encoding="utf-8")
    assert "lng: 'en'" in setup and "LanguageDetector" not in setup
    assert "--lang=en-US" in (ROOT / "tauri/src-tauri/src/main.rs").read_text(encoding="utf-8")
