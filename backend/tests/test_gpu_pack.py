"""The GPU pack in pieces (GitHub refuses a file of 2 GiB or more) and in one file."""

import collections
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import config
from backend.services import gpu_setup

WHOLE = bytes(range(256)) * 40
PIECES = {"voix-studio-gpu.tar.gz.part1": WHOLE[:4000], "voix-studio-gpu.tar.gz.part2": WHOLE[4000:8000], "voix-studio-gpu.tar.gz.part3": WHOLE[8000:]}
SHA = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731
PINNED = (SHA(WHOLE), len(WHOLE), [(name, len(data), SHA(data)) for name, data in PIECES.items()])


class PackTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "assembled"
        for name, value in (("expected", lambda: PINNED), ("folders", lambda: [self.root])):
            patcher = mock.patch.object(gpu_setup, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, files):
        for name, data in files.items():
            (self.root / name).write_bytes(data)

    def assemble(self, files):
        gpu_setup.assemble([(name, io.BytesIO(data)) for name, data in files.items()], self.out)

    def test_pieces_are_found_and_put_together(self):
        self.put(PIECES)
        self.assertEqual([p.name for p in gpu_setup.find_pack()], list(PIECES))
        self.assertIsNone(gpu_setup.pack_problem(gpu_setup.find_pack()))
        self.assemble(dict(reversed(PIECES.items())))  # in any order
        self.assertEqual(self.out.read_bytes(), WHOLE)

    def test_one_single_file_still_works(self):
        self.put({"voix-studio-gpu.tar.gz": WHOLE})
        self.assertEqual([p.name for p in gpu_setup.find_pack()], ["voix-studio-gpu.tar.gz"])
        self.assemble({"whatever the person named it.gz": WHOLE})
        self.assertEqual(self.out.read_bytes(), WHOLE)

    def test_a_missing_piece_is_named(self):
        two = {name: data for name, data in PIECES.items() if not name.endswith("part2")}
        self.put(two)
        self.assertEqual(gpu_setup.pack_problem(gpu_setup.find_pack()), ("missing", "voix-studio-gpu.tar.gz.part2"))
        with self.assertRaises(gpu_setup.PackError) as refused:
            self.assemble(two)
        self.assertEqual((refused.exception.code, refused.exception.part), ("missing", "voix-studio-gpu.tar.gz.part2"))
        self.assertFalse(self.out.exists())

    def test_a_damaged_piece_is_named(self):
        bad = {**PIECES, "voix-studio-gpu.tar.gz.part3": b"x" * len(PIECES["voix-studio-gpu.tar.gz.part3"])}
        with self.assertRaises(gpu_setup.PackError) as refused:
            self.assemble(bad)
        self.assertEqual((refused.exception.code, refused.exception.part), ("damaged", "voix-studio-gpu.tar.gz.part3"))
        self.assertFalse(self.out.exists())
        self.put({**PIECES, "voix-studio-gpu.tar.gz.part1": PIECES["voix-studio-gpu.tar.gz.part1"][:10]})  # cut download
        self.assertEqual(gpu_setup.pack_problem(gpu_setup.find_pack()), ("damaged", "voix-studio-gpu.tar.gz.part1"))

    def test_a_disk_too_full_is_said_before_writing(self):
        usage = collections.namedtuple("usage", "total used free")
        with mock.patch("shutil.disk_usage", lambda path: usage(10**12, 10**12, 100)):
            with self.assertRaises(gpu_setup.PackError) as refused:
                self.assemble(PIECES)
        self.assertEqual(refused.exception.code, "disk")
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
