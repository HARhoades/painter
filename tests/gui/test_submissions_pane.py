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


def test_clicking_the_video_plays_or_pauses_it(qtbot):
    if not fv.has_multimedia():
        pytest.skip("QtMultimedia isn't installed")
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget
    media = fv.MediaView()
    qtbot.addWidget(media)
    media.resize(400, 300)
    media.show()
    clicks = []
    media.toggle_play = lambda: clicks.append(1)
    middle = QPoint(media.video.width() // 2, media.video.height() // 2)
    qtbot.mouseClick(media.video, Qt.LeftButton, pos=middle)
    assert len(clicks) == 1
    inner = [c for c in media.video.findChildren(QWidget) if c.isVisible()]
    for child in inner:                                       # the picture's own window
        qtbot.mouseClick(child, Qt.LeftButton, pos=QPoint(5, 5))
    assert len(clicks) == 1 + len(inner)
    qtbot.mouseClick(media.video, Qt.RightButton, pos=middle)   # only a left click
    assert len(clicks) == 1 + len(inner)
    assert "play or pause" in media.video.toolTip()


def test_back_and_forward_10_seconds_stay_within_the_recording(qtbot):
    if not fv.has_multimedia():
        pytest.skip("QtMultimedia isn't installed")

    class Player:                                    # stands in for QMediaPlayer
        def __init__(self, at, end):
            self.at, self.end = at, end

        def position(self):
            return self.at

        def duration(self):
            return self.end

        def setPosition(self, ms):                   # noqa: N802 - Qt name
            self.at = ms

    media = fv.MediaView()
    qtbot.addWidget(media)
    real, media.player = media.player, Player(25_000, 60_000)
    media.fwd_btn.click()
    assert media.player.at == 35_000
    media.back_btn.click()
    media.back_btn.click()
    assert media.player.at == 15_000
    media.player.at = 4_000
    media.back_btn.click()
    assert media.player.at == 0                      # not before the start
    media.player.at = 55_000
    media.fwd_btn.click()
    assert media.player.at == 60_000                 # not past the end
    media.player = real
    assert media.back_btn.toolTip() == "Back 10 seconds"
    assert media.fwd_btn.toolTip() == "Forward 10 seconds"
    assert media.slider.objectName() == "mediabar"


def test_the_player_controls_fit_the_narrowest_pane(painter_qapp, qtbot):
    if not fv.has_multimedia():
        pytest.skip("QtMultimedia isn't installed")
    from painter.gui.views.grade_session import PANE_MIN
    media = fv.MediaView()
    qtbot.addWidget(media)
    assert media.minimumSizeHint().width() <= PANE_MIN[1] - 20     # the pane's 10 px padding
    media.set_rate(1.25)                                             # the widest speed label
    media.show()
    media.resize(180, 200)
    qtbot.wait(20)
    assert not media.rate_btn.isVisible() and media.slider.width() >= fv.BAR_LEAST
    media.resize(240, 200)
    qtbot.wait(20)
    assert media.rate_btn.isVisible() and media.slider.width() >= fv.BAR_LEAST
    assert media.rate_btn.width() >= media.rate_btn.fontMetrics().horizontalAdvance("1.25×")
    media.set_rate(1.0)
    row = media.layout().itemAt(1).layout()                          # one row, buttons first
    assert [row.itemAt(i).widget() for i in range(row.count())] == [
        media.back_btn, media.play_btn, media.fwd_btn, media.rate_btn, media.slider,
        media.time]
    assert media.back_btn.sizeHint().height() <= 24                  # the bar's height, about
    media.show()
    media.resize(180, 200)
    qtbot.wait(20)
    assert not media.time.isVisible()                                # narrow: on the tooltip
    media.resize(420, 200)
    qtbot.wait(20)
    assert media.time.isVisible()
    assert media.play_btn.toolTip() == "Play"
    media._show_playing(True)
    assert media.play_btn.toolTip() == media.play_btn.accessibleName() == "Pause"
    from painter.gui.style import build_qss
    assert "QSlider#mediabar::sub-page:horizontal" in build_qss()
    assert "#F4BE4F" in build_qss().split("QSlider#mediabar::sub-page:horizontal", 1)[1][:90]


class FakePlayer:
    """Stands in for QMediaPlayer: records seeks, rate and play/pause."""

    def __init__(self, at=0, end=60_000, playing=False):
        self.at, self.end, self.playing, self.seeks, self.rate = at, end, playing, [], 1.0

    def position(self):
        return self.at

    def duration(self):
        return self.end

    def setPosition(self, ms):                       # noqa: N802 - Qt name
        self.at = ms
        self.seeks.append(ms)

    def setPlaybackRate(self, r):                    # noqa: N802 - Qt name
        self.rate = r

    def pitchCompensationAvailability(self):         # noqa: N802 - Qt name
        from PySide6.QtMultimedia import QMediaPlayer
        return QMediaPlayer.PitchCompensationAvailability.Available

    def setPitchCompensation(self, on):              # noqa: N802 - Qt name
        self.pitch = on

    def playbackState(self):                         # noqa: N802 - Qt name
        from PySide6.QtMultimedia import QMediaPlayer
        return QMediaPlayer.PlayingState if self.playing else QMediaPlayer.PausedState

    def play(self):
        self.playing = True

    def pause(self):
        self.playing = False


def media_view(qtbot, **kw):
    if not fv.has_multimedia():
        pytest.skip("QtMultimedia isn't installed")
    media = fv.MediaView()
    qtbot.addWidget(media)
    media.real_player, media.player = media.player, FakePlayer(**kw)
    media.slider.setRange(0, media.player.end)
    return media


def test_dragging_the_bar_seeks_at_most_every_120_ms_and_where_it_is_let_go(qtbot):
    """G8: a seek per mouse move piled up behind the pointer; now the latest wins."""
    media = media_view(qtbot, at=5_000, playing=True)
    media.slider.setSliderDown(True)                 # pressed: pauses
    assert media.player.playing is False
    for ms in range(10_000, 35_000, 500):            # 50 moves at once
        media.slider.setValue(ms)
        media.slider.sliderMoved.emit(ms)
    media._moved(1_000)                              # the player reports where it was
    assert media.slider.value() == 34_500            # the handle stays with the drag
    assert len(media.player.seeks) == 0              # none yet: coalesced
    qtbot.wait(fv.SEEK_EVERY_MS + 60)
    assert media.player.seeks == [34_500]            # one seek, the latest position
    media.slider.setValue(40_000)
    media.slider.setSliderDown(False)                # released: exactly there, plays on
    assert media.player.seeks[-1] == 40_000 and media.player.playing is True
    assert media.time.text().startswith("0:")


def test_a_click_on_the_bar_goes_there(painter_qapp, qtbot):
    from PySide6.QtCore import QPoint
    media = media_view(qtbot)
    media.resize(400, 200)
    media.show()
    qtbot.wait(20)
    bar = media.slider
    qtbot.mousePress(bar, Qt.LeftButton, pos=QPoint(bar.width() * 3 // 4, bar.height() // 2))
    assert 0.65 * 60_000 < bar.value() < 0.85 * 60_000          # near three quarters, not a step
    qtbot.mouseRelease(bar, Qt.LeftButton, pos=QPoint(bar.width() * 3 // 4, bar.height() // 2))
    assert media.player.seeks and media.player.seeks[-1] == bar.value()


def test_speed_menu_and_keys(qtbot):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    media = media_view(qtbot, at=20_000)
    chosen = []
    media.rate_changed.connect(chosen.append)
    menu = media.speed_menu()
    assert [a.text() for a in menu.actions()] == ["1×", "1.25×", "1.5×", "2×"]
    menu.actions()[2].trigger()
    assert media.player.rate == 1.5 and media.rate_btn.text() == "1.5×" and chosen == [1.5]
    assert media.player.pitch is True                # voices keep their pitch
    for key, at in ((Qt.Key_Right, 25_000), (Qt.Key_Left, 20_000)):
        media.keyPressEvent(QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
        assert media.player.at == at
    media.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier))
    assert media.player.playing is True
    assert all(w.focusPolicy() == Qt.NoFocus for w in (media.play_btn, media.rate_btn,
                                                      media.slider))


def test_the_speed_is_remembered_for_the_next_recording_and_run(window, setup, downloads):
    from painter.config import load_settings
    g = start(window, setup)
    g.files.viewer.set_media_rate(1.0)
    g.files.viewer._rate_chosen(2.0)                 # as the player's menu does
    assert window.session.settings.media_rate == 2.0
    assert load_settings(window.session.settings_path).media_rate == 2.0
    assert g.files.viewer.media_rate == 2.0


def test_open_terminal_starts_one_in_the_file_s_folder(tmp_path, qtbot, opened, monkeypatch):
    started = []
    monkeypatch.setattr(fv, "LAUNCH", lambda cmd, cwd: started.append((cmd, cwd)))
    monkeypatch.setattr(fv, "terminal_command", lambda: ["term"])
    viewer = fv.FileViewer()
    qtbot.addWidget(viewer)
    page = tmp_path / "Roe; rm -rf" / "notes.txt"             # odd names never reach the command
    page.parent.mkdir()
    page.write_text("hi", encoding="utf-8")
    assert not viewer.terminal_btn.isVisibleTo(viewer)       # nothing shown yet
    viewer.show_file(page)
    assert viewer.terminal_btn.isVisibleTo(viewer)
    assert viewer.terminal_btn.property("role") == viewer.folder_btn.property("role") == "link"
    viewer.terminal_btn.click()
    assert started == [(["term"], str(page.parent))]
    row = [viewer.name_row.itemAt(i).widget() for i in range(viewer.name_row.count())]
    assert row.index(viewer.terminal_btn) == row.index(viewer.folder_btn) + 1
    viewer.set_wide(True)                                     # stacked: on the action row
    row = [viewer.action_row.itemAt(i).widget() for i in range(viewer.action_row.count())]
    assert row.index(viewer.terminal_btn) == row.index(viewer.folder_btn) + 1


def test_the_terminal_for_each_system():
    has = lambda *names: (lambda n: n in names)                # noqa: E731
    assert fv.terminal_command("win32", has("wt.exe")) == ["wt.exe", "-d", "."]
    assert fv.terminal_command("win32", has()) == ["powershell.exe", "-NoExit"]
    assert fv.terminal_command("darwin", has()) == ["open", "-a", "Terminal", "."]
    assert fv.terminal_command("linux", has("xterm")) == ["xterm"]
    assert fv.terminal_command("linux", has()) is None
    assert fv.open_terminal(Path("/no/such/folder/x.txt")) is False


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


# ---- the grid layout: students and rubric above, submissions and score below ---------
def test_grid_puts_students_and_rubric_above_and_submissions_and_score_below(
        window, setup, downloads):
    prefs = window.views["connect"].rubric_prefs
    prefs.load()
    prefs.layout_buttons["grid"].setChecked(True)
    assert window.session.settings.grade_layout == "grid"
    g = start(window, setup)
    assert g.outer.count() == 2 and g.outer.widget(1) is g.bottom
    assert g.split.count() == 2 and g.split.indexOf(g.score_w) == -1     # students, rubric
    assert g.bottom.widget(0) is g.files and g.bottom.widget(1) is g.score_w
    assert g.files.wide_by_width                                         # list placed by width
    g.files.popout_btn.click()
    assert g.files.window() is g.files_window and g.bottom.count() == 1   # the score stays
    g.files_window.close()
    assert g.bottom.widget(0) is g.files                                  # docks back below
    g.toggle_files()
    assert not g.files.isVisibleTo(g) and g.score_w.isVisibleTo(g)
    g.toggle_files()


def test_switching_between_the_three_layouts(window, setup, downloads):
    window.session.settings.grade_layout = "grid"
    g = start(window, setup)
    for name in ("stacked", "columns", "grid", "columns"):
        window.session.settings.grade_layout = name
        g.arrange()
        rows = [g.outer.widget(i) for i in range(g.outer.count())]
        top = [g.split.widget(i) for i in range(g.split.count())]
        if name == "columns":
            assert rows == [g.split] and top[1] is g.files and top[-1] is g.score_w
            assert len(top) == 4 and g.bottom.parent() is None
        elif name == "stacked":
            assert rows == [g.split, g.files] and top[-1] is g.score_w and len(top) == 3
        else:
            assert rows == [g.split, g.bottom] and len(top) == 2
            assert [g.bottom.widget(i) for i in range(2)] == [g.files, g.score_w]


@pytest.mark.parametrize("size", [(1100, 700), (1280, 720), (1366, 768)])
def test_grid_fits_narrower_windows(window, setup, downloads, qtbot, size):
    from PySide6.QtWidgets import QScrollArea, QWidget
    window.session.settings.grade_layout = "grid"
    window.show()
    window.resize(*size)
    g = start(window, setup)
    qtbot.wait(100)
    page = g.findChild(QWidget, "page")
    assert page.minimumSizeHint().width() <= page.parentWidget().width()
    for row in (g.split, g.bottom):
        for i in range(row.count()):
            pane = row.widget(i)
            content = pane.widget() if isinstance(pane, QScrollArea) else pane
            room = pane.viewport().width() if isinstance(pane, QScrollArea) else pane.width()
            assert content.minimumSizeHint().width() <= room, (i, size)
    assert g.bottom.height() >= 400 and g.files.width() > g.score_w.width()
    from painter.gui.submissions_pane import WIDE_FROM
    beside = g.files.split.orientation() == Qt.Horizontal
    assert beside == (g.files.width() >= WIDE_FROM)                     # list beside, room allowing
    if size[0] == 1100:
        assert not beside and g.files.viewer.name_row.indexOf(g.files.viewer.terminal_btn) >= 0
    g.bottom.setSizes([900, 300])                                       # dragged wider
    qtbot.wait(50)
    assert (g.files.split.orientation() == Qt.Horizontal) == (g.files.width() >= WIDE_FROM)



# ---- which file opens first (G9) ---------------------------------------------------
def shown_name(g):
    return g.files.tree.currentItem().data(0, Qt.UserRole).name


def test_the_default_rule_opens_its_file_first_and_says_why(window, setup, downloads):
    window.session.settings.open_first_default = [{"kind": "table"}]
    g = start(window, setup)
    assert shown_name(g) == "data.csv"
    assert g.files.first_note.text() == "Opened first: data.csv (rule: CSV and TSV tables)"
    window.session.settings.open_first_default = []
    g._apply_open_rules()
    g.files.open_first()
    assert shown_name(g) != "data.csv" and not g.files.first_note.isVisibleTo(g)


def test_right_click_makes_a_rule_for_this_assignment(window, setup, downloads):
    from painter.config import load_settings
    from painter.services.submission_files import OpenRule
    window.session.settings.open_first_default = [{"kind": "table"}]
    g = start(window, setup)
    node = next(n for n in g.files.index.for_student(502).nodes if n.name == "game.py")
    choices = g.files.rule_choices(node)
    assert [c.describe() for c in choices] == ["Text and code", "Files named like *game*",
                                               "Text and code named like *game*"]
    g.files.add_rule(choices[0])                    # tried before the default
    assert shown_name(g) == "game.py"
    saved = load_settings(window.session.settings_path).open_first
    assert saved == {"7001": [{"kind": "text"}]}
    g.step(1)                                        # Ana: only a zip with main.py
    assert shown_name(g) == "src/main.py"           # a member of her archive
    g.step(-1)
    assert shown_name(g) == "game.py"                # still the rule, for every student
    g.files.ask_rules = lambda dlg: dlg.editor.set_rules([OpenRule(kind="image")]) or True
    g.files.edit_rules()
    assert shown_name(g) == "chart.png"
    assert window.session.settings.open_first["7001"] == [{"kind": "image"}]


def test_settings_edits_the_default_rules(window):
    prefs = window.views["connect"].rubric_prefs
    prefs.load()
    ed = prefs.open_rules
    ed.kind.setCurrentIndex(ed.kind.findData("video"))
    ed._add()
    ed.pattern.setText("*report*")
    ed._add()
    assert window.session.settings.open_first_default == [{"kind": "video"},
                                                          {"pattern": "*report*"}]
    ed.list.setCurrentRow(1)
    ed._move(-1)
    assert window.session.settings.open_first_default[0] == {"pattern": "*report*"}
    ed._remove()
    assert window.session.settings.open_first_default == [{"kind": "video"}]


# ---- moving about the file list -------------------------------------------------------
def folder_tree(pane):
    """outer > (inner > deep.txt, a.txt), other > b.txt, then 40 files: taller than the list."""
    from PySide6.QtWidgets import QTreeWidgetItem
    outer, other = QTreeWidgetItem(["outer"]), QTreeWidgetItem(["other"])
    inner = QTreeWidgetItem(["inner"])
    inner.addChild(QTreeWidgetItem(["deep.txt"]))
    outer.addChildren([inner, QTreeWidgetItem(["a.txt"])])
    other.addChild(QTreeWidgetItem(["b.txt"]))
    pane.tree.addTopLevelItems([outer, other]
                               + [QTreeWidgetItem([f"f{i}.txt"]) for i in range(40)])
    pane._tree_btns_enabled()
    return outer, inner, other


def test_the_list_buttons_scroll_collapse_and_expand_one_level(qtbot):
    from painter.gui.submissions_pane import SubmissionsPane
    pane = SubmissionsPane()
    qtbot.addWidget(pane)
    assert not any(b.isEnabled() for b in pane.tree_btns)        # nothing listed yet
    assert all(b.toolTip() and not b.icon().isNull() for b in pane.tree_btns)
    outer, inner, other = folder_tree(pane)
    assert all(b.isEnabled() for b in pane.tree_btns)
    pane.resize(400, 300)
    pane.show()
    bar = pane.tree.verticalScrollBar()
    pane.bottom_btn.click()
    assert bar.value() == bar.maximum() > 0
    pane.top_btn.click()
    assert bar.value() == 0
    pane.tree.expandAll()
    pane.collapse_btn.click()
    assert not any(i.isExpanded() for i in (outer, inner, other))
    pane.expand_btn.click()                       # the folders shown: outer and other
    assert outer.isExpanded() and other.isExpanded() and not inner.isExpanded()
    pane.expand_btn.click()                       # now inner shows: it opens too
    assert inner.isExpanded()


def test_a_folder_inside_a_closed_one_stays_closed(qtbot):
    from painter.gui.submissions_pane import SubmissionsPane
    pane = SubmissionsPane()
    qtbot.addWidget(pane)
    outer, inner, other = folder_tree(pane)
    other.setExpanded(True)                       # outer closed, inner inside it closed
    pane.expand_btn.click()
    assert outer.isExpanded() and not inner.isExpanded()


def test_the_list_buttons_follow_the_student(window, setup, downloads):
    g = start(window, setup)
    assert all(b.isEnabled() for b in g.files.tree_btns)
    g.files.show_student(None, "Nobody")
    assert not any(b.isEnabled() for b in g.files.tree_btns)
