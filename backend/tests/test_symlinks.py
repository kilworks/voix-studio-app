"""A Windows without the right to make links: several download threads must all learn it, not only the first."""

import os
import threading
import time

from huggingface_hub import file_download

from backend.utils import hf_offline_patch  # noqa: F401 -- installs the patches


def test_every_thread_gets_the_real_answer(tmp_path, monkeypatch):
    def refused(*args, **kwargs):
        time.sleep(0.3)  # long enough for the other threads to ask meanwhile
        raise OSError(1314, "A required privilege is not held by the client")

    monkeypatch.setenv("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    monkeypatch.setattr(os, "symlink", refused)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(file_download.are_symlinks_supported(tmp_path)))
               for _ in range(4)]
    for thread in threads:
        thread.start()
        time.sleep(0.02)
    for thread in threads:
        thread.join()
    assert answers == [False] * 4
