"""core/files.py: stored paths resolve inside the data volume only."""

import pytest

from app.core import files
from app.core.config import get_settings
from app.core.errors import NotFound


@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_stored_path_resolves_inside_the_volume(volume):
    relative = files.paper_page_path(7, "question", 3)
    assert relative == "papers/7/pages/question-003.webp"
    (volume / relative).parent.mkdir(parents=True)
    (volume / relative).write_bytes(b"img")
    assert files.resolve(relative) == (volume / relative).resolve()


@pytest.mark.parametrize("bad", ["../secret.txt", "/etc/passwd", "papers/../../x", "missing.webp"])
def test_paths_outside_the_volume_or_missing_are_404(volume, bad):
    (volume.parent / "secret.txt").write_text("no")
    with pytest.raises(NotFound):
        files.resolve(bad)
