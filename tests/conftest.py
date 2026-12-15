import pytest

from wingsuit.crafts import photocraft


@pytest.fixture(autouse=True)
def no_real_photocraft(monkeypatch, tmp_path):
    """The results must not depend on whether PhotoCraft is open on this PC. test_photocraft.py brings its own."""
    monkeypatch.setattr(photocraft, "_where", lambda: (tmp_path, 0))
    monkeypatch.setattr(photocraft, "shut_out", lambda: "")
