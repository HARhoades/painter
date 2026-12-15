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


# ---- grading one assignment from another's downloads (a separate grading assignment) ----
def course_like_the_user_s(tmp_path) -> Path:
    """As on the device: submissions for 280873, grade files for 280884; each student
    uploaded a zip of a folder, unpacked beside it."""
    course = tmp_path / "AI105"
    student = (course / "Build-a-Software-App---Submission_280873" / "AI105-A2-8---RHOADES-H"
               / "Azizi-Baktash_25246")
    for rel in ("Azizi-1/Azizi/Azizi.pdf", "Azizi-1/Azizi/azizi.py", "Azizi-1/Azizi/azizi.docx",
                "Azizi-1/Azizi/azizi.mp4", "Azizi-1/Azizi/cadetsync_data.json", "Azizi-1.zip"):
        put(student, rel)
    put(course, "Data-Dashboard---Submission_280877/AI105-A1-8---RHOADES-H/Arora-Shaina_25127/d.pdf")
    put(course, "manifest.csv")
    return course


def test_a_course_folder_without_this_assignment_offers_the_others(tmp_path):
    course = course_like_the_user_s(tmp_path)
    index = sf.index_submissions(course, 280884)
    assert index.assignment_dirs == [] and not index.matched
    assert [name for name, _ in sf.other_assignments(course)] == [
        "Build a Software App – Submission (280873)", "Data Dashboard – Submission (280877)"]


@pytest.mark.parametrize("pick", ["assignment", "section", "student"])
def test_a_chosen_folder_is_used_as_it_is(tmp_path, pick):
    course = course_like_the_user_s(tmp_path)
    a = course / "Build-a-Software-App---Submission_280873"
    folder = {"assignment": a, "section": a / "AI105-A2-8---RHOADES-H",
              "student": a / "AI105-A2-8---RHOADES-H" / "Azizi-Baktash_25246"}[pick]
    index = sf.index_submissions(folder, 280884)
    assert not index.matched
    assert names(index.for_student(25246).nodes) == [("Azizi-1", ["Azizi"])]
    inner = index.for_student(25246).nodes[0].children[0]
    assert [c.name for c in inner.children] == ["azizi.docx", "azizi.mp4", "Azizi.pdf",
                                               "azizi.py", "cadetsync_data.json"]



# ---- which file opens first (G9) ---------------------------------------------------
def test_open_first_rules_in_order_then_nearest_largest_by_name(tmp_path):
    from painter.services.submission_files import Node, OpenRule, pick_first
    def f(name, size=10, path=None):
        return Node(name, path or tmp_path / name, size=size)
    nested = Node("final", tmp_path / "final", is_dir=True,
                  children=[f("Final Report.pdf", 900), f("talk.mp4", 5000)])
    nodes = [f("notes.pdf", 100), f("draft report.pdf", 50), f("b.mp4", 300),
             f("a.mp4", 300), nested]
    pdf, video = OpenRule(kind="pdf"), OpenRule(kind="video")
    report = OpenRule(pattern="*REPORT*")
    assert pick_first(nodes, [video]) == (nodes[3], video)      # nearest; same size: by name
    assert pick_first(nodes, [pdf])[0] is nodes[0]              # nearest, then the largest
    assert pick_first(nodes, [OpenRule("pdf", "*report*")])[0] is nodes[1]   # capitals ignored
    assert pick_first(nodes, [OpenRule(kind="word"), report])[1] == report    # first that matches
    assert pick_first(nodes, [OpenRule(kind="word")]) == (None, None)        # none: fallback
    assert pick_first(nodes, []) == (None, None)


def test_open_first_rules_read_back_and_skip_what_they_cant_read():
    from painter.services.submission_files import OpenRule, rules_from
    rules = [OpenRule("pdf", "*report*"), OpenRule(kind="video"), OpenRule(pattern="*.ipynb")]
    assert rules_from([r.to_data() for r in rules]) == rules
    assert rules_from([{"kind": "nonsense"}, {"pattern": "  "}, "x", {}]) == []
    assert rules_from(None) == []
    assert rules[0].describe() == "PDF files named like *report*"
    assert rules[2].describe() == "Files named like *.ipynb"
    word = OpenRule(kind="word")
    assert word.matches("Essay.DOCX") and not word.matches("a.xlsx")
    assert not OpenRule().matches("anything.pdf")


def test_a_pattern_suggested_from_one_student_s_file():
    from painter.services.submission_files import suggest_pattern
    assert suggest_pattern("Roe-Rick_502_Final Report.pdf", "Roe, Rick") == "*report*"
    assert suggest_pattern("lab4_notebook.ipynb") == "*notebook*"
    assert suggest_pattern("Roe_502.pdf", "Roe, Rick") is None   # nothing but the student
