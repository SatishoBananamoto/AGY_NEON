"""Safe local .env loader (never prints or logs secret values)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, Optional


DEFAULT_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

PROVIDER_ENV_MAP: Dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "chatgpt": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "google": "GEMINI_API_KEY",
    "xai": "XAI_API_KEY",
}


def save_key_to_env(env_var: str, value: str, path: Optional[Path] = None) -> Path:
    """Safely write/update one KEY=VALUE in local .env with strict 0600 permissions."""
    env_path = Path(path) if path else DEFAULT_ENV_PATH
    existing: Dict[str, str] = {}
    if env_path.exists() and env_path.is_file():
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            existing[k.strip()] = v.strip()
    existing[env_var] = value.strip()
    body = "".join(f"{k}={v}\n" for k, v in existing.items())
    fd = os.open(str(env_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
    finally:
        os.chmod(env_path, 0o600)
    return env_path


def load_local_env(path: Optional[Path] = None) -> int:
    """Load KEY=VALUE pairs from local .env into os.environ if not already set.

    Returns count of keys loaded (never returns or logs values).
    """
    env_path = Path(path) if path else DEFAULT_ENV_PATH
    if not env_path.exists() or not env_path.is_file():
        return 0
    loaded = 0
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ and val:
            os.environ[key] = val
            loaded += 1
    return loaded
