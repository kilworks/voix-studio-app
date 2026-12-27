"""An error report a person can send themselves: what broke and where, never what they typed or who they are.

Only the kind of error and the source lines are kept, not the messages: a message can quote the text being
spoken, a file name or a path with the Windows user name.
"""

import collections
import logging
import platform
import shutil
import time
import traceback
from pathlib import Path

from .. import __version__, config

_errors: collections.deque = collections.deque(maxlen=40)


class _Keep(logging.Handler):
    def emit(self, record):
        kind, _, trace = record.exc_info or (None, None, None)
        frames = traceback.extract_tb(trace) if trace else []
        where = [f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames[-8:]]
        _errors.append((
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(record.created)),
            record.name,
            kind.__name__ if kind else record.levelname,
            where or [f"{Path(record.pathname).name}:{record.lineno} {record.funcName}"],
        ))


_handler = _Keep(level=logging.ERROR)


def install() -> None:
    if _handler not in logging.getLogger().handlers:
        logging.getLogger().addHandler(_handler)


def build() -> str:
    from .gpu_setup import nvidia

    card = nvidia()
    models = sorted(p.name.removeprefix("models--").replace("--", "/") for p in config.get_models_dir().glob("models--*")) \
        if config.get_models_dir().is_dir() else []
    lines = [
        f"Voix Studio {__version__}",
        f"System: {platform.system()} {platform.version()} {platform.machine()}",
        f"Graphics card: {f'{card[0]}, {card[1]} MB' if card else 'no NVIDIA card'}",
        f"Free disk: {shutil.disk_usage(config.get_data_dir()).free / 1e9:.0f} GB",
        f"Models on disk: {', '.join(models) or 'none'}",
        "",
        f"Errors since the application started: {len(_errors)}",
    ]
    for when, logger, kind, where in _errors:
        lines.append(f"{when} {logger} {kind}")
        lines.extend(f"    {line}" for line in where)
    return "\n".join(lines) + "\n"
