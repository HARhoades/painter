"""G5: finding a student's downloaded files, and what may open them."""
from pathlib import Path
import zipfile

import pytest

import painter.services.submission_files as sf

REFUSED = "py js vbs bat cmd ps1 exe msi lnk hta jar scr html url reg com dll".split()


def put(root: Path, rel: str, data: bytes = b"x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def names(nodes):
    return [(n.name, [c.name for c in n.children]) if n.children else n.name for n in nodes]


@pytest.mark.parametrize("ext", REFUSED + ["", "unknownext"])
def test_scripts_programs_and_unknown_types_never_open_outside(ext):
    assert not sf.may_open_externally(f"work.{ext}" if ext else "work")


@pytest.mark.parametrize("name", ["a.docx", "a.DOCM", "b.xlsm", "c.pptx", "d.pdf", "e.mp4",
                                  "f.wav", "g.png"])
def test_office_pdf_media_and_images_may_open_outside(name):
    assert sf.may_open_externally(name)


def test_a_double_suffix_is_judged_by_the_last():
    assert not sf.may_open_externally("report.docx.exe")
    assert sf.kind_of("report.exe.pdf") == "pdf"


def test_kinds():
    assert [sf.kind_of(n) for n in ("a.PDF", "b.jpg", "c.mp3", "d.mov", "e.csv", "f.py",
                                    "g.docx", "h.zip", "i.bin")] == [
        "pdf", "image", "audio", "video", "table", "text", "office", "zip", "other"]


def test_default_layout_with_section_folders_and_an_unpacked_archive(tmp_path):
    a = tmp_path / "Game_7001"
    put(a, "A1-8/Doe-Jane_501/report.pdf")
    put(a, "A1-8/Doe-Jane_501/game.zip")
    put(a, "A1-8/Doe-Jane_501/game/main.py")
    put(a, "A1-8/Doe-Jane_501/~$report.docx")
    put(a, "A1-8/Doe-Jane_501/Thumbs.db")
    put(a, "A2-8/Roe-Rick_502/essay.docx")
    put(tmp_path, "Other_7002/Doe-Jane_501/x.pdf")
    index = sf.index_submissions(tmp_path, 7001)
    assert index.assignment_dirs == [a]
    jane = index.for_student(501)
    assert names(jane.nodes) == [("game", ["main.py"]), "report.pdf"]
    assert jane.folders == [a / "A1-8" / "Doe-Jane_501"]
    assert names(index.for_student(502).nodes) == ["essay.docx"]
    assert index.for_student(999).nodes == []


def test_flat_layout(tmp_path):
    a = tmp_path / "Game_7001"
    put(a, "Doe-Jane_501__report.pdf")
    put(a, "Doe-Jane_501__game.zip")
    put(a, "Doe-Jane_501__game/main.py")
    put(a, "Roe-Rick_502__essay.docx")
    index = sf.index_submissions(tmp_path, 7001)
    assert names(index.for_student(501).nodes) == [("game", ["main.py"]), "report.pdf"]
    assert index.for_student(501).folders == [a]


def test_an_archive_not_unpacked_lists_its_files_and_opens_one_marked(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "mark_from_internet", lambda p, h: marked.append(p))
    marked = []
    a = tmp_path / "Game_7001" / "Doe-Jane_501"
    a.mkdir(parents=True)
    with zipfile.ZipFile(a / "work.zip", "w") as zf:
        zf.writestr("src/main.py", "print(1)")
        zf.writestr("__MACOSX/src/._main.py", "x")
    node = sf.index_submissions(tmp_path, 7001).for_student(501).nodes[0]
    assert node.kind == "zip" and [c.member for c in node.children] == ["src/main.py"]
    out = sf.extract_member(node.path, "src/main.py", "https://h")
    assert out.read_text() == "print(1)" and marked == [out]


def test_an_unsafe_archive_member_is_refused(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../../evil.py", "x")
    with pytest.raises(ValueError):
        sf.extract_member(z, "../../evil.py")


def test_the_root_can_be_the_assignment_folder_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "default_download_root", lambda: tmp_path / "Downloads")
    a = tmp_path / "Game_7001"
    put(a, "Doe-Jane_501/r.pdf")
    assert sf.assignment_dirs(a, 7001) == [a]
    assert sf.find_root(["", tmp_path / "nowhere", tmp_path], 7001) == tmp_path
    assert sf.find_root([tmp_path / "nowhere"], 7001) is None


def test_a_course_folder_under_the_default_download_folder_is_found(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "default_download_root", lambda: tmp_path / "Downloads")
    put(tmp_path, "Downloads/SI105/Game_7001/Doe-Jane_501/r.pdf")
    assert sf.find_root([], 7001) == tmp_path / "Downloads" / "SI105"
