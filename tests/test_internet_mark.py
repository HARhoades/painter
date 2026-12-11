"""G5: every downloaded or unpacked file gets the internet mark (Windows)."""
from pathlib import Path
import zipfile

import painter.storage.files as files


def test_the_mark_says_internet_and_where_from():
    assert files.zone_text("https://school.instructure.com") == (
        "[ZoneTransfer]\r\nZoneId=3\r\nHostUrl=https://school.instructure.com/\r\n")


def test_nothing_happens_outside_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "IS_WINDOWS", False)
    f = tmp_path / "a.docm"
    f.write_text("x")
    assert files.mark_from_internet(f, "https://h") is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.docm"]


def test_on_windows_the_stream_is_written(tmp_path, monkeypatch):
    # On Linux "name:Zone.Identifier" is an ordinary file: enough to see what is written.
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    f = tmp_path / "a.docm"
    f.write_text("x")
    assert files.mark_from_internet(f, "https://h") is None
    assert (tmp_path / "a.docm:Zone.Identifier").read_text().startswith("[ZoneTransfer]")


def test_a_failure_is_a_line_not_an_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    note = files.mark_from_internet(tmp_path / "missing" / "a.pdf", "")
    assert note and "could not mark a.pdf" in note


def test_mark_tree_counts_every_file(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    (tmp_path / "d" / "e").mkdir(parents=True)
    for name in ("d/a.py", "d/e/b.xlsm"):
        (tmp_path / name).write_text("x")
    marked, problems = files.mark_tree(tmp_path / "d", "")
    assert (marked, problems) == (2, [])


def test_downloads_and_unpacked_files_are_marked(tmp_path, monkeypatch):
    from painter.services import submissions
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    archive = tmp_path / "src.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("inner/macro.docm", "x")

    class Fake:
        base = "https://school.instructure.com"

    def fake_download(canvas, url, target, size):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read_bytes())
        return files.FetchResult(True) if hasattr(files, "FetchResult") else True

    monkeypatch.setattr(submissions, "download", fake_download)
    out = submissions._fetch_one(Fake(), {"url": "u"}, tmp_path / "s", "work.zip", True)
    assert not out.failed
    assert (tmp_path / "s" / "work.zip:Zone.Identifier").exists()
    marks = list((tmp_path / "s" / "work").rglob("*:Zone.Identifier"))
    assert [Path(m).name for m in marks] == ["macro.docm:Zone.Identifier"]
