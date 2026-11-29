"""Make the cad_spec package importable when running from a source checkout."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _has_v0_api() -> bool:
    try:
        import verifiers
    except ImportError:
        return False
    return hasattr(verifiers, "Rubric") and hasattr(verifiers, "SingleTurnEnv")


def pytest_configure(config):
    config.addinivalue_line("markers", "v0_api: needs the verifiers v0 API (Rubric, SingleTurnEnv), gone in 0.4")


def pytest_collection_modifyitems(config, items):
    if _has_v0_api():
        return
    skip = pytest.mark.skip(reason="verifiers v0 API absent (verifiers 0.4 or later); see tests/test_v1.py")
    for item in items:
        if "v0_api" in item.keywords:
            item.add_marker(skip)
