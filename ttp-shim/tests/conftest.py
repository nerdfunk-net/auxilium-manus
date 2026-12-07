from __future__ import annotations

import pytest

from app.config import get_settings

TOKEN = "t" * 40


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    monkeypatch.setenv("TTP_SHIM_TOKEN", TOKEN)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
