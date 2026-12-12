"""Rubric grading G5 in the window: the Grade screen's submissions pane, the
viewers, the allowlist for other programs, and marking earlier downloads."""
from __future__ import annotations

from pathlib import Path
import zipfile

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPdfWriter  # noqa: E402

import painter.gui.file_viewers as fv  # noqa: E402
import painter.services.submission_files as sf  # noqa: E402
import painter.storage.files as files  # noqa: E402
from tests.gui.test_grade_screen import rubrics, setup, start  # noqa: E402,F401


def make_pdf(path: Path) -> None:
    w = QPdfWriter(str(path))
    p = QPainter(w)
    p.drawText(QRectF(100, 100, 3000, 400), "Hello")
    p.end()


def make_png(path: Path) -> None:
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor("#8A9C72"))
    img.save(str(path))


@pytest.fixture
def downloads(tmp_path, window, monkeypatch):
    """Downloads for assignment 7001: Rick (502) by section, Ana (503) has a zip."""
    monkeypatch.setattr(sf, "default_download_root", lambda: tmp_path / "nothing-here")
    root = tmp_path / "SI105"
    rick = root / "DATE-Scenario_7001" / "A2-8" / "Roe-Rick_502"
    rick.mkdir(parents=True)
    make_pdf(rick / "report.pdf")
    make_png(rick / "chart.png")
    (rick / "data.csv").write_text("name,score\nA,1\nB,2\n")
    (rick / "game.py").write_text("print('hi')\n")
    (rick / "macro.docm").write_bytes(b"PK fake")
    (rick / "blob.bin").write_bytes(b"\x00\x01\x02" * 10)
    (rick / "~$macro.docm").write_bytes(b"lock")
    ana = root / "DATE-Scenario_7001" / "A2-8" / "De-La-Cruz-Ana_503"
    ana.mkdir(parents=True)
    with zipfile.ZipFile(ana / "work.zip", "w") as zf:
        zf.writestr("src/main.py", "x = 1\n")
    window.session.settings.download_folder = str(root)
    return root


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(fv, "OPENER", lambda url: urls.append(url.toLocalFile()) or True)
    return urls


def tree_names(pane):
    out, it = [], [pane.tree.topLevelItem(i) for i in range(pane.tree.topLevelItemCount())]
    while it:
        item = it.pop(0)
        out.append(item.text(0).split("  ", 1)[-1])
        it = [item.child(i) for i in range(item.childCount())] + it
    return out


def pick(pane, name):
    items = pane.tree.findItems(name, Qt.MatchEndsWith | Qt.MatchRecursive, 0)
    pane.tree.setCurrentItem(items[0])
    return pane.viewer


def test_the_selected_student_s_files_are_listed_and_the_first_shown(window, setup, downloads):
    g = start(window, setup)
    pane = g.files
    assert pane.isVisibleTo(g) and g.files_btn.text() == "Hide submissions"
    assert tree_names(pane) == ["blob.bin", "chart.png", "data.csv", "game.py", "macro.docm",
                                "report.pdf"]                 # ~$ lock file hidden
    assert pane.viewer.title.full == "blob.bin"          # the first file, whatever it is
    assert pane.viewer.stack.currentWidget() is pane.viewer.message     # binary: not shown


def test_each_kind_shows_in_the_pane(window, setup, downloads, opened):
    g = start(window, setup)
    v = pick(g.files, "report.pdf")
    assert v.stack.currentWidget() is v.pdf[0] and v.pdf[1].pageCount() == 1
    v = pick(g.files, "chart.png")
    assert v.stack.currentWidget() is v.image and not v.image.pixmap.isNull()
    v = pick(g.files, "data.csv")
    assert v.stack.currentWidget() is v.table and v.table.rowCount() == 2
    assert v.table.horizontalHeaderItem(1).text() == "score"
    v = pick(g.files, "game.py")
    assert v.stack.currentWidget() is v.text and "print('hi')" in v.text.toPlainText()
    assert v.text.isReadOnly() and not v.external_btn.isVisibleTo(v)    # never runs
    v = pick(g.files, "macro.docm")
    assert v.stack.currentWidget() is v.message and "Protected View" in v.message.text()
    assert v.external_btn.isVisibleTo(v)
    v.external_btn.click()
    assert opened == [str(downloads / "DATE-Scenario_7001" / "A2-8" / "Roe-Rick_502" /
                          "macro.docm")]


def test_scripts_and_unknown_files_never_go_to_another_program(tmp_path, opened):
    for name in ("x.py", "x.js", "x.vbs", "x.bat", "x.cmd", "x.ps1", "x.exe", "x.msi", "x.lnk",
                 "x.hta", "x.jar", "x.scr", "x.html", "x.unknown", "report.docx.exe"):
        (tmp_path / name).write_text("x")
        assert fv.open_externally(tmp_path / name) is False
    assert opened == []
    (tmp_path / "ok.docx").write_text("x")
    assert fv.open_externally(tmp_path / "ok.docx") is True
    assert fv.open_externally(tmp_path / "missing.docx") is False


def test_switching_student_lists_theirs_and_opens_a_copy_from_an_archive(window, setup,
                                                                       downloads):
    g = start(window, setup)
    g.step(1)
    pane = g.files
    assert pane.student == (503, "De La Cruz, Ana")
    assert tree_names(pane) == ["work.zip", "src/main.py"]
    assert pane.viewer.title.full == "src/main.py"       # first file inside the archive
    assert pane.viewer.text.toPlainText() == "x = 1\n"
    assert pane.viewer.path != downloads and "painter-zip-" in str(pane.viewer.path)


def test_a_student_with_nothing_downloaded_and_a_missing_folder(window, setup, downloads):
    (downloads / "DATE-Scenario_7001" / "A2-8" / "Roe-Rick_502").rename(
        downloads / "DATE-Scenario_7001" / "A2-8" / "Someone_999")
    g = start(window, setup)
    assert g.files.tree.topLevelItemCount() == 0
    assert "No files for Roe, Rick" in g.files.viewer.message.text()
    window.session.settings.download_folder = str(downloads.parent / "elsewhere")
    g = start(window, setup)
    assert "No downloaded files for this assignment were found" in g.files.where.text()


def test_change_folder_is_remembered_for_the_course(window, setup, downloads, tmp_path):
    window.session.settings.download_folder = ""
    g = start(window, setup)
    assert g.files.index is None
    g.files.pick = lambda parent, start: str(downloads)
    g.files.change_btn.click()
    assert window.session.settings.submission_roots == {"100": str(downloads)}
    assert "report.pdf" in tree_names(g.files)
    g = start(window, setup)                                # opened again: found at once
    assert g.files.root == downloads


def test_the_pane_can_be_hidden_and_stays_hidden(window, setup, downloads):
    g = start(window, setup)
    g.files_btn.click()
    assert not g.files.isVisibleTo(g) and g.files_btn.text() == "Show submissions"
    assert window.session.settings.grade_files_open is False
    g = start(window, setup)
    assert not g.files.isVisibleTo(g)


def test_settings_marks_files_downloaded_earlier(window, downloads, monkeypatch):
    monkeypatch.setattr(files, "IS_WINDOWS", True)
    window.session.settings.base_url = "https://school.instructure.com"
    prefs = window.views["connect"].download_prefs
    prefs.pick_folder = lambda parent, start: str(downloads)
    prefs.mark_earlier()
    assert prefs.mark_result.text().startswith("Marked 8 files in")
    mark = downloads / "DATE-Scenario_7001" / "A2-8" / "Roe-Rick_502" / "macro.docm:Zone.Identifier"
    assert "HostUrl=https://school.instructure.com/" in mark.read_text()


def test_video_plays_in_the_pane_or_says_why_not(tmp_path, qtbot, opened):
    viewer = fv.FileViewer()
    qtbot.addWidget(viewer)
    clip = tmp_path / "talk.mp4"
    clip.write_bytes(b"not really a video")
    assert viewer.show_file(clip) == "media"
    assert viewer.external_btn.isVisibleTo(viewer)          # media may go to another program
    qtbot.waitUntil(lambda: viewer.stack.currentWidget() is viewer.message, timeout=5000)
    assert "can't play this file" in viewer.message.text()
    viewer.show_message("x")                                 # stops the player


def test_the_pane_pops_out_to_its_own_window_and_docks_back(window, setup, downloads):
    g = start(window, setup)
    g.files.popout_btn.click()
    assert g.files_window is not None and g.files.window() is g.files_window
    assert g.files_btn.text() == "Dock submissions" and g.files.popout_btn.text() == "Dock"
    assert "report.pdf" in tree_names(g.files)              # still follows the student
    g.step(1)
    assert g.files.student[0] == 503
    g.files_window.close()
    assert g.files_window is None and g.split.widget(1) is g.files
    assert g.files_btn.text() == "Hide submissions" and g.files.popout_btn.text() == "Pop out"
    g.files.popout_btn.click()
    window.go("grade_setup")                                 # leaving docks it too
    assert g.files_window is None and g.split.widget(1) is g.files


def test_grading_from_another_assignment_s_downloads(window, setup, tmp_path, monkeypatch):
    """The grade file is for 7001, but students submitted to 7005 (a separate grading
    assignment): the pane offers 7005, and remembers it for 7001."""
    monkeypatch.setattr(sf, "default_download_root", lambda: tmp_path / "nothing-here")
    course = tmp_path / "SI105"
    rick = course / "Build-a-Game_7005" / "A2-8" / "Roe-Rick_502"
    (rick / "game" / "game").mkdir(parents=True)
    make_pdf(rick / "game" / "game" / "report.pdf")
    (rick / "game" / "game" / "main.py").write_text("print(5)\n")
    (rick / "game.zip").write_bytes(b"PK")
    window.session.settings.download_folder = str(course)
    g = start(window, setup)
    pane = g.files
    assert pane.index is None and pane.others.isVisibleTo(g)
    assert pane.others.itemText(1) == "Build a Game (7005)"
    pane.others.activated.emit(1)
    assert tree_names(pane) == ["game", "game", "main.py", "report.pdf"]
    assert pane.viewer.title.full == "main.py"
    v = pick(pane, "report.pdf")
    assert v.stack.currentWidget() is v.pdf[0] and v.pdf[1].pageCount() == 1
    assert window.session.settings.submission_folders == {"7001": str(course / "Build-a-Game_7005")}
    g = start(window, setup)                                  # opened again: straight there
    assert g.files.index is not None and not g.files.others.isVisibleTo(g)


def test_change_folder_to_a_student_s_own_folder(window, setup, downloads):
    other = downloads / "DATE-Scenario_7001"
    moved = downloads.parent / "Elsewhere_9"
    other.rename(moved)                                       # nothing for 7001 any more
    g = start(window, setup)
    g.files.pick = lambda parent, start: str(moved / "A2-8" / "Roe-Rick_502")
    g.files.change_btn.click()
    assert "report.pdf" in tree_names(g.files)
    assert window.session.settings.submission_folders["7001"].endswith("Roe-Rick_502")


@pytest.mark.parametrize("size", [(1366, 768), (1536, 864), (1920, 1080)])
def test_the_grade_screen_fits_the_window(window, setup, downloads, qtbot, size):
    """Side by side, from a 1366-wide laptop up (1920x1080 at 125% is 1536):
    nothing past the right edge, and no pane's content wider than the pane (which
    cut it off). Narrower windows use the stacked layout (tests below)."""
    from PySide6.QtWidgets import QScrollArea, QWidget
    window.show()
    window.resize(*size)
    g = start(window, setup)
    g.quick.setText("B2 C1")
    g.apply_quick()
    g.done_next()
    g.go_to("id:502")
    qtbot.wait(100)
    page = g.findChild(QWidget, "page")
    assert page.minimumSizeHint().width() <= page.parentWidget().width()
    for i in range(g.split.count()):
        pane = g.split.widget(i)
        content = pane.widget() if isinstance(pane, QScrollArea) else pane
        room = pane.viewport().width() if isinstance(pane, QScrollArea) else pane.width()
        assert content.minimumSizeHint().width() <= room, (i, size)
    codes = g.cats_widget.parentWidget().parentWidget()
    assert codes.horizontalScrollBar().maximum() == 0
    assert g.strip.body_w.height() >= g.strip.body_w.minimumSizeHint().height()


# ---- the stacked layout (Settings › Rubrics › Grade screen layout) ----------------------
def test_settings_chooses_the_grade_screen_layout(window):
    prefs = window.views["connect"].rubric_prefs
    prefs.load()
    assert prefs.layout_buttons["columns"].isChecked()
    prefs.layout_buttons["stacked"].setChecked(True)
    assert window.session.settings.grade_layout == "stacked"


def test_stacked_puts_the_submissions_full_width_underneath(window, setup, downloads):
    window.session.settings.grade_layout = "stacked"
    g = start(window, setup)
    assert g.outer.widget(1) is g.files and g.split.count() == 3
    assert g.files.split.orientation() == Qt.Horizontal          # file list beside the viewer
    assert g.files.width() > g.split.widget(1).width()            # wider than the rubric pane
    g.files.popout_btn.click()
    assert g.files.window() is g.files_window
    g.files_window.close()
    assert g.outer.widget(1) is g.files                            # docks back underneath
    window.session.settings.grade_layout = "columns"
    window.go("grade_setup")
    g = start(window, setup)
    assert g.split.widget(1) is g.files and g.split.count() == 4 and g.outer.count() == 1
    assert g.files.split.orientation() == Qt.Vertical


def test_a_layout_changed_in_settings_applies_when_back_on_the_grade_screen(window, setup,
                                                                          downloads):
    g = start(window, setup)
    window.go("connect")
    window.views["connect"].rubric_prefs.layout_buttons["stacked"].setChecked(True)
    window.go("grade_session")
    assert g.outer.widget(1) is g.files


@pytest.mark.parametrize("size", [(1100, 700), (1280, 720)])
def test_stacked_fits_narrower_windows(window, setup, downloads, qtbot, size):
    from PySide6.QtWidgets import QScrollArea, QWidget
    window.session.settings.grade_layout = "stacked"
    window.show()
    window.resize(*size)
    g = start(window, setup)
    qtbot.wait(100)
    page = g.findChild(QWidget, "page")
    assert page.minimumSizeHint().width() <= page.parentWidget().width()
    for i in range(g.split.count()):
        pane = g.split.widget(i)
        content = pane.widget() if isinstance(pane, QScrollArea) else pane
        room = pane.viewport().width() if isinstance(pane, QScrollArea) else pane.width()
        assert content.minimumSizeHint().width() <= room, (i, size)
    assert g.files.height() >= 360
