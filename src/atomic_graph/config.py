"""Configuration and default paths for AtomicGraph."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DATA_DIR: Path = Path("data")
PROFILE_PATH: Path = DATA_DIR / "master_profile.yaml"
HISTORY_DIR: Path = DATA_DIR / "history"
OUTPUT_DIR: Path = DATA_DIR / "outputs"
MOCKS_DIR: Path = Path("mocks")

MISSING_METRIC_MARKER: str = "[待补充量化指标]"


@dataclass(frozen=True)
class Settings:
    """Runtime settings resolved from environment variables and defaults."""

    data_dir: Path = DATA_DIR
    profile_path: Path = PROFILE_PATH
    history_dir: Path = HISTORY_DIR
    output_dir: Path = OUTPUT_DIR
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.15

    @property
    def has_real_api_key(self) -> bool:
        """Return True if a non-placeholder API key is configured."""
        key = self.llm_api_key.strip()
        if not key:
            return False
        placeholders = {"your-api-key", "your_api_key", "sk-xxx", "changeme"}
        return key.lower() not in placeholders


def resolve_mocks_dir() -> Path:
    """Locate the mocks/ directory from CWD or relative to repository root."""
    if MOCKS_DIR.is_dir():
        return MOCKS_DIR
    repo_root = Path(__file__).resolve().parents[2]
    candidate = repo_root / "mocks"
    if candidate.is_dir():
        return candidate
    return MOCKS_DIR


def get_settings(env_file: Path | None = None) -> Settings:
    """Load environment variables (optionally from .env) and return Settings."""
    load_dotenv(dotenv_path=env_file, override=False)

    data_dir = Path(os.getenv("ATOMIC_GRAPH_DATA_DIR", str(DATA_DIR)))
    profile_path = Path(
        os.getenv("ATOMIC_GRAPH_PROFILE_PATH", str(data_dir / "master_profile.yaml"))
    )
    history_dir = Path(
        os.getenv("ATOMIC_GRAPH_HISTORY_DIR", str(data_dir / "history"))
    )
    output_dir = Path(
        os.getenv("ATOMIC_GRAPH_OUTPUT_DIR", str(data_dir / "outputs"))
    )

    raw_temp = os.getenv("LLM_TEMPERATURE", "0.15")
    try:
        temperature = float(raw_temp)
    except ValueError:
        temperature = 0.15

    return Settings(
        data_dir=data_dir,
        profile_path=profile_path,
        history_dir=history_dir,
        output_dir=output_dir,
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"),
        llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
        llm_temperature=temperature,
    )
