"""The only GPU pack this build accepts.

scripts/build_windows.py writes gpu_pack.json and the installer puts it next to the server. It is a file and not
code: the processor server and the application would otherwise wait for the graphics engine to be built.
"""

import json
import sys
from pathlib import Path


def read():
    """(sha256, size, [(piece name, size, sha256)]); None without the file: a source checkout, the GPU engine.

    An empty sha256 is a build made without a graphics pack.
    """
    folder = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
    try:
        pin = json.loads((folder / "gpu_pack.json").read_text(encoding="utf-8"))
        return pin["sha256"], pin["size"], [tuple(part) for part in pin["parts"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None
