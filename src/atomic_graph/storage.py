"""YAML persistence, versioned snapshot backups, and metric inspection utilities."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

from atomic_graph.config import MISSING_METRIC_MARKER, PROFILE_PATH
from atomic_graph.schema import MasterProfile


def load_master_profile(path: Path = PROFILE_PATH) -> MasterProfile:
    """Load and validate a MasterProfile from a UTF-8 YAML file."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Master profile not found: {file_path}")

    with file_path.open("r", encoding="utf-8") as handle:
        raw_data = yaml.safe_load(handle)

    if raw_data is None:
        raise ValueError(f"Master profile file is empty: {file_path}")

    return MasterProfile.model_validate(raw_data)


def _next_snapshot_path(history_dir: Path) -> Path:
    """Compute a unique versioned snapshot path inside history_dir."""
    history_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(history_dir.glob("master_profile_*.yaml"))
    version_num = len(existing) + 1
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = history_dir / f"master_profile_v{version_num}_{timestamp}.yaml"
    while candidate.exists():
        version_num += 1
        candidate = history_dir / f"master_profile_v{version_num}_{timestamp}.yaml"
    return candidate


def save_master_profile(
    profile: MasterProfile,
    path: Path = PROFILE_PATH,
    history_dir: Optional[Path] = None,
) -> Path:
    """Persist a MasterProfile to YAML, snapshotting any existing file first.

    Before overwriting an existing file at ``path``, its exact contents are copied
    into ``history_dir`` (defaults to ``path.parent / "history"``) as
    ``master_profile_v{N}_{YYYYMMDD_HHMMSS}.yaml``.
    """
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    if file_path.exists():
        target_history_dir = Path(history_dir) if history_dir is not None else file_path.parent / "history"
        snapshot_path = _next_snapshot_path(target_history_dir)
        shutil.copy2(file_path, snapshot_path)

    profile.updated_at = datetime.now().astimezone().isoformat(timespec="seconds")

    with file_path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(
            profile.model_dump(),
            handle,
            allow_unicode=True,
            sort_keys=False,
        )

    return file_path


def find_missing_metrics(profile: MasterProfile) -> List[Tuple[str, str, str]]:
    """Scan all bullets for placeholder markers indicating missing quantitative metrics.

    Returns a list of ``(card_id, bullet_id, metric)`` tuples.
    """
    missing: List[Tuple[str, str, str]] = []
    for card in profile.experiences:
        for bullet in card.bullets:
            if MISSING_METRIC_MARKER in bullet.metric:
                missing.append((card.card_id, bullet.bullet_id, bullet.metric))
    return missing


def list_history_snapshots(history_dir: Path) -> List[Path]:
    """Return sorted snapshot files in ``history_dir``."""
    target = Path(history_dir)
    if not target.exists():
        return []
    return sorted(target.glob("master_profile_*.yaml"))
