import pytest

import gemini_manager


@pytest.fixture(autouse=True)
def _fresh_gemini_state():
    gemini_manager.reset()
    yield
    gemini_manager.reset()
