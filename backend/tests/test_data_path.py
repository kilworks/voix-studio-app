"""Stored paths when a parent folder of the app is itself called "data"."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import config


class DataPathTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def install(self, *folders):
        """A data folder with one sound in it."""
        data_dir = self.root.joinpath(*folders)
        sound = data_dir / "generations" / "a.wav"
        sound.parent.mkdir(parents=True)
        sound.write_bytes(b"x")
        patch = mock.patch.object(config, "_data_dir", data_dir)
        patch.start()
        self.addCleanup(patch.stop)
        return sound

    def test_a_sound_is_found_again_whatever_the_parent_folders_are_called(self):
        for number, folders in enumerate([("app", "data"), ("data", "app", "data"), ("data", "app", "files"), ("app", "files")]):
            with self.subTest(folders=folders):
                sound = self.install(str(number), *folders)
                stored = config.to_storage_path(sound)
                self.assertEqual(Path(stored), Path("generations/a.wav"))
                self.assertEqual(config.resolve_storage_path(stored), sound)
                self.assertEqual(config.resolve_storage_path(str(sound)), sound)

    def test_a_missing_sound_keeps_its_place(self):
        sound = self.install("data", "app", "data")
        sound.unlink()
        self.assertEqual(config.resolve_storage_path(sound), sound)

    def test_an_address_from_before_a_move_follows_the_data_folder(self):
        sound = self.install("new", "files")
        for old in (("old", "data"), ("data", "old", "data")):
            with self.subTest(old=old):
                before = self.root.joinpath(*old, "generations", "a.wav")
                self.assertEqual(config.resolve_storage_path(before), sound)


if __name__ == "__main__":
    unittest.main()
