import pytest

import gemini_manager


@pytest.fixture(autouse=True)
def _fresh_gemini_state(monkeypatch):
    monkeypatch.setenv("GEMINI_MIN_INTERVAL_SECONDS", "0")
    gemini_manager.reset()
    yield
    gemini_manager.reset()
