import pytest


@pytest.fixture(autouse=True)
def review_dir(tmp_path, monkeypatch):
    """Tests never touch the conversations kept on this computer."""
    path = tmp_path / "review"
    monkeypatch.setenv("DEPTBOT_REVIEW_DIR", str(path))
    return path
