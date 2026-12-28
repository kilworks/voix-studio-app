"""The size of a model is written once, in backend/backends/__init__.py: a screen or a guide never says another one."""

import json
import re
import unittest
from pathlib import Path

from backend.backends import get_all_model_configs

ROOT = Path(__file__).resolve().parents[2]
MODEL = r"\b(Qwen|Whisper|Kokoro|Chatterbox|0\.6B|1\.7B|4B)\b"
SIZE = r"(?<![\d.])(\d+(?:\.\d+)?) ?([GM])B\b"
MB = {cfg.model_name: cfg.size_mb for cfg in get_all_model_configs() if not cfg.added}


def said(number: str, unit: str) -> float:
    return float(number) * (1000 if unit == "G" else 1)


class ModelSizes(unittest.TestCase):
    def test_every_offered_model_has_its_size(self):
        self.assertEqual([name for name, size in MB.items() if not size], [])

    def test_no_size_beside_a_model_in_the_screens(self):
        screens = [ROOT / "app/src/i18n/locales/en/translation.json", *(ROOT / "app/src").rglob("*.tsx")]
        wrong = [
            f"{path.name}:{number}: {line.strip()[:120]}"
            for path in screens
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(MODEL, line) and re.search(SIZE, line)
        ]
        self.assertEqual(wrong, [])

    def test_the_guides_say_the_same_sizes(self):
        rows = (ROOT / "docs/REQUIREMENTS.md").read_text(encoding="utf-8").split("## Disk space")[1].split("##")[0]
        guide = (ROOT / "docs/FOR_AI_ASSISTANTS.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        packs = json.loads((ROOT / "backend/hardware_rules.json").read_text(encoding="utf-8"))["packs"].values()
        small, large = MB["qwen-tts-0.6B"], MB["qwen-tts-1.7B"]
        for text, pattern, size in (
            (rows, r"\| Qwen 1\.7B \| " + SIZE, large),
            (rows, r"\| Qwen 0\.6B \| " + SIZE, small),
            (rows, r"\| Chatterbox Turbo \| " + SIZE, MB["chatterbox-turbo"]),
            (rows, r"\| Kokoro \| " + SIZE, MB["kokoro"]),
            (guide, r"1\.7B is " + SIZE, large),
            (guide, r"0\.6B " + SIZE, small),
            (readme, r"for your PC \(" + SIZE, small),
            (readme, r"or about " + SIZE + " with what an NVIDIA", small + max(p["size"] for p in packs) / 1e6),
        ):
            found = re.search(pattern, text)
            self.assertIsNotNone(found, pattern)
            self.assertAlmostEqual(said(*found.groups()[-2:]), size, delta=60, msg=pattern)
