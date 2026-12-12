import pytest

from tests.support import isolated_settings


@pytest.fixture
def ai_settings(tmp_path):
    def build(**overrides):
        return isolated_settings(tmp_path, **overrides)

    return build
