import pytest

from wingsuit.crafts import base


@pytest.fixture(autouse=True)
def no_real_crafts(monkeypatch, tmp_path):
    """The results must not depend on which Craft apps are open on this PC. Each app's own test file brings a fake."""
    monkeypatch.setenv("WINGSUIT_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(base.Craft, "where", classmethod(lambda cls: (tmp_path, 0)))
    monkeypatch.setattr(base.Craft, "shut_out", classmethod(lambda cls: ""))
