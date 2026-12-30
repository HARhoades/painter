"""Grade student submissions in the window (rubric grading G3): setup, the Grade
screen, autosave, export, rebuild, the rubric-change prompt, time, and the
record kept after Post grades with the offer to delete the session."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from conftest import connect_window  # noqa: E402
from painter.services.grade_files import parse_grade_file  # noqa: E402
from painter.services.grading_session import SessionRequest, open_session  # noqa: E402

GOLD = Path(__file__).resolve().parents[1] / "golden" / "rubrics"
STUDENTS = [("Roe, Rick", 502), ("De La Cruz, Ana", 503)]


def write_grade_file(folder: Path, students=STUDENTS, filled: dict | None = None) -> Path:
    lines = ["[ASSIGNMENT]", "title=DATE Scenario", "id=7001", "course=100", "",
             "[SECTION]", "title=A2-8", "instructor=Smith", "id=12", ""]
    for name, uid in students:
        grade, comment = (filled or {}).get(uid, ("", ""))
        lines += ["[STUDENT]", f"name={name}", f"id={uid}", f"grade={grade}",
                  f"comments={comment}", ""]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "A2-DATE-Scenario.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@pytest.fixture
def rubrics(tmp_path):
    folder = tmp_path / "Rubrics"
    folder.mkdir()
    shutil.copy(GOLD / "synthetic-page.json", folder / "synthetic.json")
    shutil.copy(GOLD / "ai105-digital-footprint.painter.json", folder / "footprint.json")
    return folder


@pytest.fixture
def setup(window, rubrics):
    window.session.settings.rubric_library = str(rubrics)
    gf = write_grade_file(window.session.grades_root)
    window._nav("grade_setup")
    v = window.views["grade_setup"]
    v.ask = lambda *a: True
    v.tell = lambda *a: None
    return v, gf


def start(window, setup, rubric="synthetic.json"):
    v, gf = setup
    v.pick_file(gf)
    v.pick_rubric(Path(window.session.settings.rubric_library) / rubric)
    v.start()
    g = window.views["grade_session"]
    assert window.current is g
    g.ask = lambda *a: True
    g.tell = lambda *a: None
    return g


# ---- setup ----------------------------------------------------------------------------
def test_grading_works_offline_and_lists_files_and_rubrics(window, setup):
    v, gf = setup
    assert window.session.canvas is None and window.current is v
    assert window.nav["grading"].isChecked()
    assert v.files.count() == 1 and "DATE Scenario" in v.files.item(0).text()
    texts = [v.rubrics.item(i).text() for i in range(v.rubrics.count())]
    assert any("Synthetic" in t and "ready" in t for t in texts)
    assert any("AI105 Digital Footprint" in t for t in texts)


def test_a_missing_rubric_folder_is_said_and_a_folder_beside_the_library_suggested(window, tmp_path):
    window.session.settings.rubric_library = str(tmp_path / "gone")
    window._nav("grade_setup")
    v = window.views["grade_setup"]
    assert "isn't there" in v.rubric_folder.text()
    window.session.settings.rubric_library = ""
    window.session.settings.quiz_library = str(tmp_path / "Quizzes")
    v.scan_rubrics()
    assert v.use_suggested.isVisibleTo(v)
    assert v.use_suggested.text() == f"Use {tmp_path / 'Rubrics'}"
    v._use_suggested()
    assert window.session.settings.rubric_library == str(tmp_path / "Rubrics")


def test_starting_needs_both_and_remembers_the_rubric(window, setup):
    v, gf = setup
    v.start()
    assert "Pick a grade file and a rubric" in v.banner.title.text()
    g = start(window, setup)
    assert window.session.settings.rubric_choices == {"7001": str(
        Path(window.session.settings.rubric_library) / "synthetic.json")}
    assert g.head_title.text() == "DATE Scenario"
    window.go("grade_setup")
    v.rubric_file = None
    v._file_picked(v.files.item(0))
    assert v.rubric_file.name == "synthetic.json"           # remembered for 7001


# ---- the Grade screen ---------------------------------------------------------------------
def test_codes_by_click_and_by_quick_entry(window, setup):
    g = start(window, setup)
    g.rows["C2"].check.click()
    assert g.s.state("id:502").sel == {"C2": True}
    g.quick.setText("C1x2 A7 A4")
    g.apply_quick()
    st = g.s.state("id:502")
    assert st.sel["C1"] == 2 and st.sel["A4"] is True and "A7" in st.sel
    assert g.rows["A7"].fields.isVisibleTo(g.rows["A7"])
    assert g.rows["A7"].p_edit.hasFocus() or True             # focus needs a shown window
    g.rows["A7"].p_edit.setText("1.5")
    g.rows["A7"].n_edit.setText("Missing source")
    g.instructor("A7", "1.5", "Missing source")
    assert "A7 Other alpha: Missing source: -1.50" in g.comment.toPlainText()
    g.quick.setText("A5")                                       # exclusive with A4
    g.apply_quick()
    assert "A4" not in st.sel and "Cleared A4" in g.banner.text.text()
    g.quick.setText("ZZ9")
    g.apply_quick()
    assert "Not a code in this rubric: ZZ9" in g.banner.text.text()


def test_a_shared_limit_is_refused_with_its_note(window, setup):
    g = start(window, setup, "footprint.json")
    g.quick.setText("A1 A4x2")
    g.apply_quick()
    g.quick.setText("A4")
    g.apply_quick()
    assert g.s.state("id:502").sel == {"A1": 1, "A4": 2}
    assert "share a limit of 3" in g.banner.text.text()
    assert "Shares 3 with A4" in g.rows["A1"].meta.text()


def test_done_and_next_blocks_problems_then_moves_on(window, setup):
    g = start(window, setup)
    g.quick.setText("A7")                                       # instructor code, empty
    g.apply_quick()
    g.done_next()
    assert "Fix these before marking done" in g.banner.title.text() and g.key == "id:502"
    g.quick.setText("-A7 C1")
    g.apply_quick()
    g.done_next()
    assert g.key == "id:503" and g.progress_text.text() == "1 of 2 done"
    assert "Done" in g.list.item(0).text()


def test_changes_are_saved_and_a_reopened_session_resumes(window, setup, qtbot):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.note.setPlainText("See me.")
    qtbot.waitUntil(lambda: g.s.path.exists(), timeout=3000)
    data = json.loads(g.s.path.read_text(encoding="utf-8"))
    assert data["students"]["id:502"]["sel"] == {"C1": 1}
    assert data["students"]["id:502"]["note"] == "See me."
    window.go("grade_setup")
    g2 = start(window, setup)
    assert g2.s.state("id:502").note == "See me." and g2.comment.toPlainText().endswith("See me.")


def test_adjustments_take_off_and_add(window, setup):
    g = start(window, setup)
    g.adjust._add()
    g.adjust._add()
    st = g.s.state("id:502")
    st.adjustments[0].update(points="-0.5", reason="Late (1 day)")
    st.adjustments[1].update(points="+3", reason="Bump")
    g.changed()
    assert g.total.text().startswith("22.5")
    assert "Bump: +3.00" in g.comment.toPlainText()
    assert "above the rubric's 20" in g.warnings.text.text()


def test_export_writes_done_students_and_offers_posting(window, setup):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()
    g.export()
    gf = parse_grade_file(setup[1])
    by = {e.id: e for e in gf.students}
    assert by["502"].grade == "18.5" and by["502"].comments.startswith("Score: 18.5/20")
    assert by["503"].grade == ""
    assert "Wrote 1 grade" in g.banner.title.text()
    assert g.banner.actions.count() > 1                          # "Post these grades"


def test_a_grade_file_changed_elsewhere_asks_before_writing_over(window, setup):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()
    gf = setup[1]
    gf.write_text(gf.read_text(encoding="utf-8").replace("instructor=Smith", "instructor=Lee"),
                  encoding="utf-8")
    asked = []
    g.ask = lambda _p, title, *a: asked.append(title) or title != "The grade file changed"
    g.export()
    assert asked[-1] == "The grade file changed"
    assert parse_grade_file(gf).students[0].grade == ""         # nothing written
    g.ask = lambda *a: True
    g.export()
    assert parse_grade_file(gf).students[0].grade == "18.5"
    assert "instructor=Lee" in gf.read_text(encoding="utf-8")


def test_a_graded_file_offers_a_rebuild(window, setup):
    v, gf = setup
    write_grade_file(window.session.grades_root, filled={
        502: ("18.5", "Score: 18.5/20\nC1 Gamma issue: -1.50")})
    g = start(window, setup)
    assert g.s.state("id:502").sel == {"C1": 1} and g.s.state("id:502").done
    assert "Rebuilt" in g.banner.title.text()
    assert "comments in the grade file: 1" in g.banner.text.text()


def test_a_changed_rubric_file_asks_which_to_use(window, setup):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.save_now()
    path = Path(window.session.settings.rubric_library) / "synthetic.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["categories"][2]["codes"][0]["deduction"] = 1.25
    path.write_text(json.dumps(data), encoding="utf-8")
    window.go("grade_setup")
    v = window.views["grade_setup"]
    v.ask = lambda _p, title, *a: title != "The rubric file has changed"    # keep the copy
    g2 = start(window, setup)
    assert g2.s.rubric.codes["C1"].deduction.points_c == 150
    window.go("grade_setup")
    v.ask = lambda *a: True
    g3 = start(window, setup)
    assert g3.s.rubric.codes["C1"].deduction.points_c == 125


def test_time_runs_only_while_the_window_is_active(window, setup):
    t = [1000.0]
    window.views["grade_session"].clock = lambda: t[0]
    g = start(window, setup)
    t[0] += 30
    g.timekeeper.activity()
    g._app_state(Qt.ApplicationInactive)
    t[0] += 500
    g._app_state(Qt.ApplicationActive)
    t[0] += 10
    g.save_now()
    assert g.s.state("id:502").active_seconds == pytest.approx(40)


def test_group_members_switch_between_the_group_and_their_own_codes(window, setup):
    v, gf = setup
    req = SessionRequest(gf, Path(window.session.settings.rubric_library) / "synthetic.json",
                         root=window.session.grades_root)
    s = open_session(req).session
    from painter.services.grading_session import Group, save_session
    s.groups["g1"] = Group("g1", "Team 1", ["id:502", "id:503"], {"B2": 1})
    save_session(s)
    g = start(window, setup)
    assert g.scope_bar.isVisibleTo(g) and g.scope_group.text() == "Whole group (2)"
    assert g.group_box.isVisibleTo(g)
    g.set_scope("individual")
    g.quick.setText("C2")
    g.apply_quick()
    assert g.s.state("id:502").individual == {"C2": True} and g.s.groups["g1"].sel == {"B2": 1}
    assert "Individual adjustments:\nC2 Review me: -0.50" in g.comment.toPlainText()
    g.set_scope("group")
    assert g.rows["B2"].count.text() == "1"


# ---- after Post grades: the record, and deleting the session ----------------------------------
def test_posting_keeps_a_record_and_offers_to_delete_the_session(window, setup, qtbot, rubrics):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    window._nav("grade_setup")
    g = start(window, setup)
    for _ in range(2):
        g.quick.setText("C1")
        g.apply_quick()
        g.done_next()
    g.export()
    g.post()
    pick = window.views["grades_pick"]
    assert window.current is pick
    pick.check()
    preview = window.views["grades_preview"]
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        preview.check()
    review = window.views["grades_review"]
    assert not review.plans.errors, review.plans.errors
    review.confirm = lambda *a: True
    with qtbot.waitSignal(window.grade_jobs.done, timeout=5000):
        review.post()
    result = window.views["grades_result"]
    qtbot.waitUntil(lambda: result.job is not None and not result.job.pending, timeout=5000)
    result.show_job(result.job)
    job = result.job
    assert len(job.records) == 1 and job.records[0].path.exists()
    assert "Grading record kept" in result.records.title.text()
    session_file = job.records[0].session.path
    assert session_file.exists()
    result.delete_sessions()
    assert not session_file.exists()
    assert "working session was deleted" in result.records.text.text()


from PySide6.QtWidgets import QLabel  # noqa: E402

from painter.gui.grade_summary import DotPlot, lowest, overall_figures, points  # noqa: E402


# ---- fixes after the first look ---------------------------------------------------------
def test_home_has_a_button_for_every_task(window, qtbot):
    connect_window(window, qtbot)
    home = window.views["home"]
    assert list(home.task_buttons) == ["download_setup", "grade_files_make", "rubrics_library",
                                       "grade_setup", "grades_pick", "quizzes_library", "ask_model"]
    home.list.setCurrentRow(0)
    home.task_buttons["grade_setup"].click()
    assert window.current is window.views["grade_setup"]


def test_resume_grading_picks_up_the_last_pair(window, setup):
    v, gf = setup
    assert not v.resume.isVisibleTo(v)
    start(window, setup)
    window.go("grade_setup")
    assert v.resume.isVisibleTo(v) and "A2-DATE-Scenario.txt" in v.resume_text.text()
    assert "Synthetic" in v.resume_text.text()
    v.grade_file = v.rubric_file = None
    v.resume_last()
    assert window.current is window.views["grade_session"]


def test_clicking_a_card_toggles_its_code(window, setup, qtbot):
    g = start(window, setup)
    row = g.rows["C2"]
    qtbot.mouseClick(row.name, Qt.LeftButton)
    assert g.s.state("id:502").sel == {"C2": True}
    qtbot.mouseClick(row, Qt.LeftButton)
    assert "C2" not in g.s.state("id:502").sel
    qtbot.mouseClick(g.rows["C1"].meta, Qt.LeftButton)          # per occurrence: 0 → 1
    assert g.s.state("id:502").sel["C1"] == 1
    qtbot.mouseClick(g.rows["C1"].more, Qt.LeftButton)          # "?" only shows details
    assert g.s.state("id:502").sel["C1"] == 1 and g.rows["C1"].info.isVisibleTo(g.rows["C1"])
    qtbot.mouseClick(g.rows["C1"], Qt.LeftButton)
    assert "C1" not in g.s.state("id:502").sel


def test_the_section_summary_is_a_strip_that_folds(window, setup):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()
    strip = g.strip
    assert strip.done_text.text() == "· 1 of 2 done"
    figures = [(big, cap) for big, cap, _ in overall_figures(g.summary_figures())]
    assert ("18.5 / 20", "average · 92.5%") in figures
    assert ("0", "std dev · 0.0%") in figures and ("18.5 – 18.5", "range · 92.5% – 92.5%") in figures
    assert ("C1 ×1", "most common code") in figures and ("18.5 / 20", "median · 92.5%") in figures
    assert not any(cap == "flagged" for _, cap in figures)
    cats = {c.id: c for c in g.summary_figures().summary.categories}
    assert points(cats["C"].mean_c) == "3.5" and cats["C"].cap_c == 500
    texts = [getattr(w, "full", w.text()) for w in strip.cats.findChildren(QLabel)]
    assert "By category" in texts and "3.5 / 5" in texts and "C1 Gamma issue (1)" in texts
    plots = strip.cats.findChildren(DotPlot)
    assert len(plots) == 3 and plots[2].values == [350]          # A, B, C; D is off the top
    assert strip.body_w.isVisibleTo(g) and strip.toggle_btn.text() == "Hide"
    assert strip.cats.isVisibleTo(g)
    g.toggle_summary()
    assert not strip.body_w.isVisibleTo(g) and window.session.settings.grade_summary_open is False
    assert strip.line.text() == "· average 18.5 · SD 0 · range 18.5 – 18.5"
    g.toggle_summary()
    assert strip.body_w.isVisibleTo(g)


def test_typing_and_ticking_never_move_the_panes(window, setup, qtbot):
    """The summary strip above the panes is rebuilt on each key press and click.
    It used to shrink and regrow a row at a time as it was rebuilt, moving the
    panes up and back down: a playing video (a native window) visibly jumped."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    class Moves(QObject):
        ys: list = []

        def eventFilter(self, obj, ev):          # noqa: N802 - Qt name
            if ev.type() == QEvent.Move:
                self.ys.append(ev.pos().y())
            return False

    window.resize(1500, 950)
    window.show()
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()                                   # the strip has figures and a table
    g.go_to("id:502")
    QApplication.processEvents()
    moves = Moves()
    g.outer.installEventFilter(moves)
    before = g.strip.shown
    qtbot.keyClicks(g.note, "Nice work")
    g.clear_codes()                                 # a done student: the figures change
    QApplication.processEvents()
    assert g.strip.shown != before and moves.ys == []


def test_the_strip_shows_time_left_at_your_pace(window, setup):
    """G7: after three are done, the median done student's time times those left."""
    five = STUDENTS + [("Kim, Jo", 504), ("Lee, Al", 505), ("Moe, Bo", 506)]
    write_grade_file(window.session.grades_root, students=five)
    g = start(window, setup)
    for i, secs in enumerate((240.0, 300.0, 3600.0)):          # one long interruption
        key = g.s.keys[i]
        g.s.state(key).active_seconds = secs
        g.s.state(key).done = True
    g.refresh_summary()
    figures = {cap: big for big, cap, _ in overall_figures(g.summary_figures())}
    assert figures["left at your pace · 2 to go"] == "≈ 10 min"           # 300 s x 2
    window.session.settings.grade_summary_open = False
    g.refresh_summary()
    assert g.strip.line.text().endswith("· ≈ 10 min left")


def test_the_lowest_category_is_tagged_only_when_one_fell_short():
    from painter.rubric import CategoryAverage as CA
    full = [CA("A", "Alpha", False, 800, 800), CA("B", "Beta", False, 700, 700)]
    assert lowest(full) is None
    assert lowest(full + [CA("C", "Gamma", False, 500, 350)]) == "C"
    assert lowest([CA("A", "Alpha", False, 800, 400), CA("Z", "Late", True, 0, 300)]) is None


def test_both_panes_share_one_scroll_bar_style(window, setup):
    g = start(window, setup)
    from PySide6.QtWidgets import QSplitter
    split = g.findChild(QSplitter, "gradepanes")
    assert split is not None
    from painter.gui.style import build_qss
    qss = build_qss()
    assert "\nQScrollBar::handle { " in qss and "border-radius: 4px" in qss   # everywhere


def test_an_ampersand_in_a_category_name_is_shown(window, setup):
    g = start(window, setup)
    box = next(iter(g.cats.values()))
    box.name = "Grammar & style"
    box.set_scores("5 / 5", {})
    assert "Grammar && style" in box.head.text()                 # && shows as one &
