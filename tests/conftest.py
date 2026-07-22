from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    """Aisla las rutas de la app (perfiles/cache/logs/data) en un tmp_path por test."""

    monkeypatch.setenv("AFIP_ARCA_SYNC_HOME", str(tmp_path))
    return tmp_path
