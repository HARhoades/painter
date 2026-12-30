"""atomic_write: the old file or the new one, and never a leftover .part."""
import pytest

from painter.storage import atomic
from painter.storage.atomic import atomic_write


@pytest.mark.parametrize("step", ["replace", "fsync", "block"])
def test_a_write_that_fails_leaves_the_old_file_and_no_part(tmp_path, monkeypatch, step):
    f = tmp_path / "a.json"
    f.write_text("old")

    def no(*a, **k):
        raise PermissionError("in use")
    if step == "replace":
        monkeypatch.setattr("pathlib.Path.replace", no)
    if step == "fsync":
        monkeypatch.setattr(atomic.os, "fsync", no)
    with pytest.raises(PermissionError):
        with atomic_write(f, durable=True) as fh:
            fh.write("new")
            if step == "block":
                no()
    assert f.read_text() == "old" and [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_the_error_is_the_first_one_even_if_the_part_cant_be_removed(tmp_path, monkeypatch):
    def no(*a, **k):
        raise PermissionError("can't remove")
    monkeypatch.setattr("pathlib.Path.unlink", no)
    with pytest.raises(ValueError, match="first"):
        with atomic_write(tmp_path / "a.txt"):
            raise ValueError("first")
