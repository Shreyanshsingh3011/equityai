"""Publish complete private audit files without replacing earlier inputs."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_once(path, write):
    temporary = NamedTemporaryFile(
        mode="w", dir=path.parent, encoding="utf-8", newline="", delete=False
    )
    staged = Path(temporary.name)
    try:
        with temporary:
            write(temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
        if os.name == "nt":
            # Windows rename fails if the destination is already present.
            staged.rename(path)
        else:
            os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)
