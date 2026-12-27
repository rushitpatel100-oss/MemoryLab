"""Typed local-only runtime settings; explicit process values override .env."""
import ipaddress
import math
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_CHAT_MODEL = "qwen2.5:1.5b"
DEFAULT_EMBED_MODEL = "all-minilm"
ROOT = Path(__file__).resolve().parent
KEYS = {
    "MEMORYLAB_DB_PATH", "MEMORYLAB_DEMO_MODE", "MEMORYLAB_OLLAMA_URL",
    "MEMORYLAB_CHAT_MODEL", "MEMORYLAB_EMBED_MODEL", "MEMORYLAB_CHAT_TIMEOUT",
    "MEMORYLAB_EMBED_TIMEOUT", "MEMORYLAB_TOP_K", "MEMORYLAB_MIN_SCORE",
    "MEMORYLAB_EMBED_BATCH", "MEMORYLAB_RETRIEVAL_MODE",
}


def local_base_url(value: str) -> str:
    """Do not allow private memory data to be directed to a remote host."""
    if not isinstance(value, str) or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("Ollama URL must be a loopback HTTP address without whitespace.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        local = host == "localhost" or bool(host and ipaddress.ip_address(host).is_loopback)
        port = parsed.port
    except ValueError:
        raise ValueError("Ollama URL must be a loopback HTTP address.") from None
    if (parsed.scheme != "http" or not local or parsed.username is not None
            or parsed.password is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment or port == 0):
        raise ValueError("Ollama URL must be a loopback HTTP address without credentials or a path.")
    return value.rstrip("/")


def read_dotenv(path: Path) -> dict[str, str]:
    """Read this project's simple KEY=value format; never execute shell syntax."""
    values = {}
    if not path.exists():
        return values
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or key not in KEYS or key in values:
            raise ValueError(f"Invalid, unknown or repeated .env key on line {line_number}.")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f"Unclosed .env quote on line {line_number}.")
            value = value[1:-1]
        values[key] = value
    return values


def bounded_number(env, key, default, lo, hi, cast):
    try:
        value = cast(env.get(key, str(default)))
        if not math.isfinite(value) or not lo <= value <= hi:
            raise ValueError()
        return value
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{key} must be between {lo} and {hi}.") from None


def model_tag(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,160}", value):
        raise ValueError("Ollama model tags must be nonempty names without whitespace.")
    return value


@dataclass(frozen=True)
class OllamaSettings:
    base_url: str = DEFAULT_BASE_URL
    chat_model: str = DEFAULT_CHAT_MODEL
    embedding_model: str = DEFAULT_EMBED_MODEL
    chat_timeout: float = 180
    embedding_timeout: float = 120


@dataclass(frozen=True)
class RetrievalSettings:
    mode: str = "hybrid"
    top_k: int = 3
    minimum_score: float = 0.25
    batch_size: int = 64


@dataclass(frozen=True)
class RuntimeConfig:
    db_path: Path
    demo_mode: bool
    ollama: OllamaSettings = OllamaSettings()
    retrieval: RetrievalSettings = RetrievalSettings()


def load_runtime_config(env: Mapping[str, str] | None = None, *,
                        dotenv_path: Path | None = None) -> RuntimeConfig:
    if env is None:
        env = {**read_dotenv(dotenv_path or ROOT / ".env"), **os.environ}
    elif dotenv_path is not None:
        env = {**read_dotenv(dotenv_path), **env}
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
    mode = env.get("MEMORYLAB_RETRIEVAL_MODE", "hybrid")
    if mode not in ("hybrid", "semantic", "keyword"):
        raise ValueError("MEMORYLAB_RETRIEVAL_MODE must be hybrid, semantic or keyword.")
    ollama = OllamaSettings(
        local_base_url(env.get("MEMORYLAB_OLLAMA_URL", DEFAULT_BASE_URL)),
        model_tag(env.get("MEMORYLAB_CHAT_MODEL", DEFAULT_CHAT_MODEL)),
        model_tag(env.get("MEMORYLAB_EMBED_MODEL", DEFAULT_EMBED_MODEL)),
        bounded_number(env, "MEMORYLAB_CHAT_TIMEOUT", 180, 1, 600, float),
        bounded_number(env, "MEMORYLAB_EMBED_TIMEOUT", 120, 1, 600, float),
    )
    retrieval = RetrievalSettings(
        mode,
        bounded_number(env, "MEMORYLAB_TOP_K", 3, 1, 10, int),
        bounded_number(env, "MEMORYLAB_MIN_SCORE", .25, 0, 1, float),
        bounded_number(env, "MEMORYLAB_EMBED_BATCH", 64, 1, 256, int),
    )
    return RuntimeConfig(path.resolve(), flag == "1", ollama, retrieval)
