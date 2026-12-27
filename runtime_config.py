"""Validate local database and launcher isolation before opening any storage."""

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class RuntimeConfig:
    db_path: Path
    demo_mode: bool


def load_runtime_config(env: Mapping[str, str] | None = None) -> RuntimeConfig:
    env = os.environ if env is None else env
    flag = env.get("MEMORYLAB_DEMO_MODE", "0")
    if flag not in ("0", "1"):
        raise ValueError("MEMORYLAB_DEMO_MODE must be 0 or 1.")
    raw_path = env.get("MEMORYLAB_DB_PATH", "memorylab.db")
    if not raw_path.strip() or raw_path == ":memory:":
        raise ValueError("MEMORYLAB_DB_PATH must be a nonempty file path.")
    path = Path(raw_path).expanduser()
    if path.is_dir() or not path.parent.is_dir():
        raise ValueError("The memory database needs an existing parent directory and a file path.")
    if flag == "1":
        # Only the isolated launcher supplies a dedicated temporary directory.
        # Reject manual demo toggles, relative paths, and symlink redirections.
        raw_dir = env.get("MEMORYLAB_DEMO_DIR", "")
        if not raw_dir or not path.is_absolute() or path.is_symlink():
            raise ValueError("Launch isolated demo mode with python -m scripts.launch_v1_demo.")
        directory = Path(raw_dir)
        expected = directory.resolve() / "demo.sqlite3"
        if (directory.is_symlink() or not directory.is_absolute()
                or not directory.is_dir()
                or directory.resolve().parent != Path(tempfile.gettempdir()).resolve()
                or not directory.name.startswith("memorylab_v1_demo_")
                or path.resolve() != expected):
            raise ValueError("Demo mode requires the launcher's isolated temporary database.")
    return RuntimeConfig(path.resolve(), flag == "1")
