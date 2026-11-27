"""Milestone 1 tests: Pydantic v2 schema validation and versioned YAML storage."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from atomic_graph.config import MISSING_METRIC_MARKER
from atomic_graph.schema import AtomicBullet, MasterProfile
from atomic_graph.storage import (
    find_missing_metrics,
    list_history_snapshots,
    load_master_profile,
    save_master_profile,
)

GOLDEN_PROFILE_PATH = Path(__file__).resolve().parents[1] / "mocks" / "golden_master_profile.yaml"


def test_load_golden_master_profile() -> None:
    """golden_master_profile.yaml must load and validate without any error."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    assert isinstance(profile, MasterProfile)
    assert profile.version == "1.0.0"
    assert profile.hard_facts.name == "林默"
    assert profile.hard_facts.city == "武汉"
    assert "星辰企服咨询有限公司" in profile.hard_facts.companies
    assert "Docker" in profile.hard_facts.skills_exposed
    assert len(profile.experiences) == 1
    assert len(profile.experiences[0].bullets) == 3
    assert len(profile.experiences[0].pitfalls) == 2
    assert "fde_solution" in profile.experiences[0].angle_hints
    assert "ai_engineering" in profile.experiences[0].angle_hints


def test_save_creates_versioned_history_snapshots(tmp_path: Path) -> None:
    """Consecutive saves must snapshot previous versions into data/history/."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    target_path = tmp_path / "data" / "master_profile.yaml"
    history_dir = tmp_path / "data" / "history"

    # First save: creates master_profile.yaml, no previous file to snapshot
    save_master_profile(profile, target_path)
    assert target_path.exists()
    assert list_history_snapshots(history_dir) == []

    # Second save: modifies profile and should snapshot v1 before overwriting
    profile_v2 = profile.model_copy(deep=True)
    profile_v2.version = "1.1.0"
    profile_v2.hard_facts.city = "深圳"
    save_master_profile(profile_v2, target_path)

    snapshots_after_second = list_history_snapshots(history_dir)
    assert len(snapshots_after_second) == 1
    archived_v1 = load_master_profile(snapshots_after_second[0])
    assert archived_v1.version == "1.0.0"
    assert archived_v1.hard_facts.city == "武汉"

    # Third save: should create a second snapshot containing v1.1.0
    profile_v3 = profile_v2.model_copy(deep=True)
    profile_v3.version = "1.2.0"
    save_master_profile(profile_v3, target_path)

    snapshots_after_third = list_history_snapshots(history_dir)
    assert len(snapshots_after_third) == 2
    reloaded = load_master_profile(target_path)
    assert reloaded.version == "1.2.0"
    assert reloaded.updated_at != ""


def test_validation_error_missing_companies() -> None:
    """Missing hard_facts.companies must raise ValidationError."""
    raw = yaml.safe_load(GOLDEN_PROFILE_PATH.read_text(encoding="utf-8"))
    broken = copy.deepcopy(raw)
    del broken["hard_facts"]["companies"]

    with pytest.raises(ValidationError):
        MasterProfile.model_validate(broken)


@pytest.mark.parametrize("bad_bullet_id", ["", "invalid", "exp01", "123_b1", "exp 01_b1", "exp01_p1"])
def test_validation_error_invalid_bullet_id(bad_bullet_id: str) -> None:
    """Malformed bullet_id must raise ValidationError."""
    with pytest.raises(ValidationError):
        AtomicBullet(
            bullet_id=bad_bullet_id,
            focus_tag="测试",
            action="动作",
            tech_detail="技术细节",
            metric="指标",
            raw_evidence="证据",
        )


def test_find_missing_metrics() -> None:
    """find_missing_metrics detects bullets tagged with [待补充量化指标]."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    assert find_missing_metrics(profile) == []

    profile.experiences[0].bullets[0].metric = f"{MISSING_METRIC_MARKER} 显著减少人工核对工作量"
    missing = find_missing_metrics(profile)
    assert len(missing) == 1
    card_id, bullet_id, metric = missing[0]
    assert card_id == "exp_01"
    assert bullet_id == "exp01_b1"
    assert MISSING_METRIC_MARKER in metric
