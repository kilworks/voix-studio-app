import unittest
import tempfile
from unittest import mock

from backend import config
from backend.services import game_lines


class GameLinesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        from pathlib import Path

        patcher = mock.patch.object(config, "get_data_dir", lambda: Path(folder.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_parse_rejects_bad_and_duplicate_ids(self):
        rows = game_lines.parse("a.csv", "identifiant;personnage;texte;ton\na1;X;Hi;énervé\nA1;X;Hi;\n../x;X;Hi;\nCON;X;Hi;\n".encode())
        self.assertEqual([r.get("rejected", False) for r in rows], [False, True, True, True])
        self.assertEqual(game_lines.tone_name("Calme"), "calm")
        for never in ("laugh", "angry", "rire"):  # the models cannot do them: not offered, not accepted
            self.assertIsNone(game_lines.tone_name(never))
        self.assertIsNone(game_lines.tone_name("sleepy"))

    def test_project_name_cannot_leave_the_folder(self):
        for name in ("../x", "a/b", "nul", ""):
            with self.assertRaises(ValueError):
                game_lines.create(name)

    def test_a_stale_edit_is_refused(self):
        game_lines.save("p", {"cast": {}, "lines": [{"id": "a", "character": "", "text": "x", "tone": "", "version": 1, "chosen": "", "takes": []}]})
        game_lines.edit_line("p", "a", 1, {"text": "mine"})
        with self.assertRaises(game_lines.Conflict):
            game_lines.edit_line("p", "a", 1, {"text": "theirs"})
        self.assertEqual(game_lines.load("p")["lines"][0]["text"], "mine")

    def test_an_unknown_gpu_pack_is_refused(self):
        import asyncio
        import io

        from fastapi import HTTPException, UploadFile

        from backend.routes.cuda import import_gpu_pack

        with self.assertRaises(HTTPException) as refused:
            asyncio.run(import_gpu_pack([UploadFile(io.BytesIO(b"not the pack"), filename="x.tar.gz")]))
        self.assertEqual(refused.exception.status_code, 400)
        self.assertEqual(list((config.get_data_dir() / "backends").rglob("*.exe")), [])

    def test_the_model_follows_the_card_memory(self):
        from backend.services import cuda, gpu_setup

        usable = ("24 GB card", 24576, 8.9, "576.02")
        with mock.patch.object(cuda, "get_cuda_binary_path", lambda: None):  # nothing installed: the processor computes
            self.assertEqual(gpu_setup.recommended_size(usable), "0.6B")
        with mock.patch.object(cuda, "is_cuda_active", lambda: True):
            self.assertEqual(gpu_setup.recommended_size(usable), "1.7B")
            self.assertEqual(gpu_setup.recommended_size(("8 GB card", 8192, 8.6, "576.02")), "1.7B")
            self.assertEqual(gpu_setup.recommended_size(("6 GB card", 6144, 7.5, "576.02")), "0.6B")
            self.assertEqual(gpu_setup.recommended_size(None), "0.6B")

    def test_the_large_model_warns_where_it_can_fill_the_memory(self):
        import asyncio

        from backend.routes.cuda import get_gpu_setup
        from backend.services import setup

        def warned(sold_gb, variant="cpu"):
            seen = sold_gb * 1024 - 300  # Windows keeps a little for itself
            with mock.patch.object(setup, "_ram_total_mb", lambda: seen), mock.patch.dict("os.environ", VOICEBOX_BACKEND_VARIANT=variant):
                return asyncio.run(get_gpu_setup())["large_model_ram_gb"]

        self.assertEqual([warned(gb) for gb in (8, 16, 24, 32)], [8, 16, None, None])
        self.assertIsNone(warned(16, "cuda"))  # the card holds the model
        with mock.patch.object(setup, "_ram_total_mb", lambda: None):
            self.assertIsNone(asyncio.run(get_gpu_setup())["large_model_ram_gb"])

    def test_the_pack_next_to_the_installer_is_found(self):
        from pathlib import Path

        from backend.services import gpu_setup

        folder = config.get_data_dir() / "install from here"
        folder.mkdir()
        (folder / gpu_setup.PACK_NAME).write_bytes(b"x")
        (config.get_data_dir() / "installer_dir.txt").write_text(str(folder), encoding="utf-16")
        with mock.patch.object(Path, "home", lambda: config.get_data_dir() / "nobody"):
            self.assertEqual(gpu_setup.find_pack(), [folder / gpu_setup.PACK_NAME])

    def test_every_speech_path_is_marked(self):
        """The OpenAI-compatible route calls generate_chunked directly; a voice effect erases the mark."""
        import asyncio
        import io

        import numpy as np
        import soundfile as sf

        from backend.routes.openai_compat import encode_audio
        from backend.utils import chunked_tts, effects, synthetic

        class Speaker:
            async def generate(self, *args):
                return np.zeros(2400, np.float32), 24000

        marked = []
        with mock.patch.object(synthetic, "watermark", lambda audio, rate: marked.append(rate) or audio):
            asyncio.run(chunked_tts.generate_chunked(Speaker(), "Hi.", {}))
            self.assertEqual(len(marked), 1)
            effects.apply_effects(np.zeros(2400, np.float32), 24000, effects.BUILTIN_PRESETS["deep_voice"]["effects_chain"])
            self.assertEqual(len(marked), 2)
        for kind in ("wav", "flac"):
            content, _ = encode_audio(np.zeros(2400, np.float32), 24000, kind)
            with sf.SoundFile(io.BytesIO(content)) as sound:
                self.assertEqual(sound.title, synthetic.TITLE, kind)

    def test_an_interrupted_gpu_install_leaves_nothing_half_done(self):
        import tarfile

        from backend.routes import cuda as route
        from backend.services import cuda

        root = config.get_data_dir() / "backends"
        target = root / "cuda"
        target.mkdir(parents=True)

        def dies_midway(tar, path, **kwargs):
            (path / cuda.get_cuda_exe_name()).write_bytes(b"half")
            raise OSError("disk full")

        archive = root / "pack.tar.gz"
        with tarfile.open(archive, "w:gz"):
            pass
        with mock.patch.object(tarfile.TarFile, "extractall", dies_midway), self.assertRaises(OSError):
            route._extract(archive, target)
        self.assertEqual(list(root.rglob(cuda.get_cuda_exe_name())), [])

    def test_the_export_is_at_the_rate_it_says(self):
        import io
        import json
        import zipfile

        import numpy as np
        import soundfile as sf

        sound = config.get_data_dir() / "s.wav"
        sf.write(sound, np.zeros(24000, np.float32), 24000)
        game_lines.save("p", {"cast": {}, "lines": [{"id": "a", "character": "", "text": "x", "tone": "", "version": 1, "chosen": "t", "takes": ["t"]}]})
        take = mock.Mock(audio_path=str(sound), profile_id="v", created_at=__import__("datetime").datetime(2026, 1, 1))
        db = mock.Mock(get=lambda *a: take, query=lambda *a: [])
        shown = {"lines": [{"id": "a", "character": "", "text": "x", "tone": "", "chosen": "t", "state": "ok"}]}
        with mock.patch.object(game_lines, "view", lambda db, name: shown):
            for rate in (24000, 48000):
                data = zipfile.ZipFile(io.BytesIO(game_lines.export_zip(db, "p", rate))).read("a.wav")
                self.assertEqual((sf.info(io.BytesIO(data)).samplerate, sf.info(io.BytesIO(data)).frames), (rate, rate))


if __name__ == "__main__":
    unittest.main()
