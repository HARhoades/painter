"""Model assistance beside the Grade screen. A mixin for GradeSessionView
(views/grade_session.py): what the panel is told is open, the wording a model suggests
beside the grader's note, and the room the panel takes.

Nothing a model writes changes a code, points or a grade. Wording goes in only when the
grader says so, as if typed, so saving, exporting and the grading record need nothing new.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QPlainTextEdit, QVBoxLayout, QWidget,
)

from painter.errors import InvalidInput
from painter.gui.assist import Assist, Item, More
from painter.gui.chat_sources import pick_submitted
from painter.gui.chat_text import as_typed
from painter.gui.submissions_pane import canvas_id
from painter.gui.widgets import Banner, Card, button, clear, hbox, label, plain, show_now
from painter.services import ai_categories as cats
from painter.services import ai_chat as chat
from painter.services import ai_grading as ag
from painter.services.ai_course import submitted
from painter.services.grading_actions import GROUP
from painter.services.grading_session import is_done

STUDENT, SECTION = "student", "section"
# The panes need this much width with everything showing; with less, and the panel open,
# a drop-down stands in for the list of students (and, in columns, for the submissions).
ROOM = {"columns": 1110, "stacked": 850, "grid": 640}
COLUMN_FILES = 274                     # of it, the submissions in their own column


@dataclass
class Rewording:
    """A returned grade file being looked at. What is left is worked out again each time,
    so a note edited meanwhile is compared as it is now."""
    source: tuple                      # (conversation, exchange, file) ids; (): from Ask
    text: str
    skipped: set = field(default_factory=set)
    undo: list = field(default_factory=list)       # what "Use all" replaced

    def look(self, s) -> None:
        got = ag.compare_grades(s, self.text)
        self.unknown = got.unknown
        self.rows = [r for r in got.rows if (r.key, r.target) not in self.skipped]


class WordingCard(Card):
    """Suggested wording beside the grader's own."""
    use = Signal(str)
    keep = Signal()

    def __init__(self, row: ag.Reworded, title: str):
        super().__init__("primary", padding=12)
        self.row, self.editor = row, None
        self.body.addWidget(as_typed(title, "h2"))
        new = row.was != row.now
        if new:
            self._pair("Yours", row.was or "(empty)")
            self.now = self._pair("Suggested", row.now or "(empty)")
        for code, (was, now) in row.codes.items():
            self._pair(f"Yours, in {code}", was or "(empty)")
            self._pair(f"Suggested, in {code}", now or "(empty)")
        for line in (*row.differs, row.why):
            if line:
                self.body.addWidget(as_typed(line, "muted"))
        self.yes = button("Use this wording", "primary", lambda: self.use.emit(self.wording()))
        self.edit_btn = button("Edit it", "", self.edit)
        self.no = button("Keep mine" if row.can else "OK", "", lambda: self.keep.emit())
        self.yes.setVisible(row.can)
        self.edit_btn.setVisible(row.can and new)
        self.body.addWidget(self.yes)
        self.body.addLayout(hbox(self.edit_btn, self.no, None))

    def _pair(self, head: str, text: str) -> QWidget:
        self.body.addWidget(label(head, "muted"))
        w = as_typed(text)
        self.body.addWidget(w)
        return w

    def edit(self) -> None:
        self.editor = QPlainTextEdit(self.row.now)
        self.editor.setAccessibleName("Suggested wording")
        self.editor.setFixedHeight(110)
        self.body.insertWidget(self.body.indexOf(self.now), self.editor)
        self.now.hide()
        self.edit_btn.hide()
        self.editor.setFocus()

    def wording(self) -> str:
        return self.editor.toPlainText().strip() if self.editor else self.row.now


class AssistMixin:
    """Needs the Grade screen's widgets. Call _assist_setup() once they are built."""

    def _assist_setup(self) -> None:
        self.assist_tab = STUDENT
        self.panel_open, self.compact = False, False
        self.summary_here = False                  # the summary folds while it's narrow
        self._forget_wording()
        self.reworded = Banner()                   # a returned grade file, over the panes
        self.page.insertWidget(self.page.indexOf(self.banner) + 1, self.reworded)
        self.who_bar = QWidget()                   # instead of the list of students
        self.who_box = QComboBox()
        self.who_box.setAccessibleName("Student")
        self.who_box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.who_box.setMinimumContentsLength(36)
        self.who_box.activated.connect(lambda i: self.go_to(self.s.keys[i]))
        self.who_count = label("", "muted")
        row = hbox(self.who_box, self.who_count, None)
        self.who_bar.setLayout(row)
        self.who_bar.hide()
        self.page.insertWidget(self.page.indexOf(self.outer), self.who_bar)

    def _forget_wording(self) -> None:
        self.wordings: dict[str, tuple] = {}       # subject -> (exchange id, text)
        self.used: dict[str, tuple] = {}           # subject -> (what it replaced, now)
        self.review: Rewording | None = None
        self.cards: list[WordingCard] = []
        self._cards_for = None

    def _wording_box(self) -> QWidget:
        """Under the notes, in the score pane."""
        self.wording = QWidget()
        self.wording_lay = QVBoxLayout(self.wording)
        self.wording_lay.setContentsMargins(0, 0, 0, 0)
        self.wording.hide()
        return self.wording

    # ---- what the panel is told ----
    def assist(self) -> Assist | None:
        s = self.s
        if s is None or self.key is None:
            return None
        one = self.assist_tab == STUDENT
        shared = ag.assignment_of(s) in self.session.settings.shared_chats
        group = s.group_of(self.key) is not None
        return Assist(
            pane="grading", category=cats.NOTE if one else cats.GENERAL, student_info=True,
            about=ag.about_student(s, self.key) if one else ag.about_section(s, shared),
            items=self._open_items, show=self._show_answer, showing=self._showing,
            hint="Ask about this student's work, or the section. Enter sends it, Shift+Enter "
                 "starts a new line.",
            about_it="Ask for the wording of your note, or about the grading. The model gets "
                     f"the rubric and {'the group' if group else 'this student'}'s codes and "
                     "notes as they are when you send. It can't change codes, points or grades."
            if one else "One conversation for the "
            f"{'whole assignment' if shared else 'section'}. Each message takes along the "
            "rubric and whichever student is open.",
            shown=(*(x for x, _ in self.wordings.values()),
                   self.review.source if self.review else None),
            more=self._more(one), title=ag.titled(s, self.key) if one else
            "All sections" if shared else f"Section {s.section_title}".strip(),
            categories=(cats.NOTE, cats.GENERAL) if one else
            (cats.GENERAL, cats.NOTE, cats.GRADES),
            subject=ag.subject(s, self.key), place=ag.place_of(s),
            whose=ag.whose(s, self.key if one else None),
            tabs=[(STUDENT, "This group" if group else "This student"), (SECTION, "Section")],
            tab=self.assist_tab, set_tab=self.set_assist_tab,
            option=None if one else ("Share across all sections", shared, self.share_sections),
            note=self.suggest_note, noted=self._noted, fits=lambda f: f.grades,
            settle_first=False)

    def set_assist_tab(self, name: str) -> None:
        self.assist_tab = name
        self.assist_changed.emit()

    def share_sections(self, on: bool) -> None:
        """One conversation for every section of this assignment, from now on. Those
        there are stay as they are."""
        st, which = self.session.settings, ag.assignment_of(self.s)
        st.shared_chats = [x for x in st.shared_chats if x != which] + [which] * on
        self.session.save()
        self.assist_changed.emit()

    def _open_items(self, conv) -> list[Item]:
        s = self.s
        out = [Item("The rubric.txt", ag.rubric_text(s.rubric)),
               Item(f"Grading of {ag.titled(s, self.key)}.txt", ag.student_text(s, self.key),
                    cats.STUDENT, True)]
        if any(f.role == cats.GRADED and f.auto for f in conv.files):    # asked for before
            out.append(self._everyone())
        return out

    def _everyone(self) -> Item:
        return Item("Everyone done so far.txt", ag.done_text(self.s), cats.GRADED, True)

    def _more(self, one: bool) -> list[More]:
        if not one:
            n = sum(is_done(self.s, k) for k in self.s.keys)
            return [More(cats.GRADED, f"Everyone done so far ({n})", "Add their grades and "
                         "comments", self._add_everyone)] if n else []
        files = self._submitted()
        title = f"What they submitted ({len(files)} file{'s' * (len(files) != 1)})"
        return [More(cats.SUBMISSION, title, "Add it" if len(files) == 1 else "Choose files…",
                     lambda: pick_submitted(self.win.panel.pane, self._submitted(),
                                            ag.titled(self.s, self.key)),
                     len(files) > 1)] if files else []

    def _submitted(self) -> list:
        if self.files.index is None:
            return []
        people = {canvas_id(k): self.s.name_of(k) for k in ag.members(self.s, self.key)}
        return submitted(self.files.index, {i: n for i, n in people.items() if i is not None})

    def _add_everyone(self) -> None:
        pane, it = self.win.panel.pane, self._everyone()
        chat.offer(pane.conv, it.name, it.text, it.role, True)
        pane.keep()
        pane.changed.emit()

    # ---- a wording for the note ----
    def suggest_note(self, x, text: str) -> None:
        """Put an answer beside the note of whoever it was asked about."""
        text = ag.note_from(text)
        if not text:
            return
        now = ag.subject(self.s, self.key)
        who = x.subject or now
        key = next((k for k in self.s.keys if ag.subject(self.s, k) == who), None)
        if key is None:
            self.banner.set("attention", "That wording was for a group that has changed",
                            "Ask again, or copy it from the answer.")
            return
        self.wordings[who] = (x.id, text)
        self.used.pop(who, None)
        self.refresh_list_row(key)
        if who == now:
            self._show_wording(bring=True)
        else:
            self.banner.clear_actions()
            self.banner.set("info", f"New wording for {plain(ag.titled(self.s, key))}",
                            "It's beside their note.")
            self.banner.add_action(button("Go to it", "link", lambda: self._go_look(key)))
            show_now(self.banner)
        self.assist_changed.emit()

    def _go_look(self, key: str) -> None:
        self.banner.clear_actions()
        self.banner.set("info")
        self.go_to(key)
        self._show_wording(bring=True)

    def _noted(self, x) -> bool:
        return any(i == x.id for i, _ in self.wordings.values())

    # ---- a whole grade file ----
    def _showing(self, conv, x, f) -> bool:
        return self.review is not None and self.review.source == (conv.id, x.id, f.key)

    def _show_answer(self, conv, x, f) -> None:
        if f.grades:
            self.compare(f.found.text, (conv.id, x.id, f.key))
        else:
            self.banner.set("info", "That isn't a grade file",
                            "Open the conversation in the full window to use it.")

    def compare(self, text: str, source: tuple = ()) -> None:
        """Show what a returned grade file words differently, student by student."""
        review = Rewording(source, text)
        try:
            review.look(self.s)
        except InvalidInput as exc:
            self.banner.set("attention", "Nothing to compare", str(exc))
            return
        self.review = review
        self._show_review()
        if not self._rows_here():
            self._next_wording()
        self.refresh_list()
        self._show_wording(bring=True)
        self.assist_changed.emit()

    def _rows_here(self) -> list[ag.Reworded]:
        """What the returned file words differently for who is open."""
        g = self.s.group_of(self.key)
        return [r for r in self.review.rows if r.key == self.key or (
            r.target == ag.GROUP_NOTE and g and r.key in g.members)] if self.review else []

    def _show_review(self) -> None:
        r = self.review
        self.reworded.clear_actions()
        if r is None:
            self.reworded.set("info")
            return
        n, shown = sum(x.can for x in r.rows), sum(not x.can for x in r.rows)
        text = [f"{shown} more differ{'s' * (shown == 1)} in ways that can't be used here."
                ] * bool(shown)
        text += [f"Not in this grade file: {plain(', '.join(r.unknown))}."] * bool(r.unknown)
        text += ["Codes, points and grades stay yours."] * bool(r.rows)
        self.reworded.set("attention" if n else "info",
                          f"New wording for {n} note{'s' * (n != 1)}" if n else
                          "Nothing left to decide" if r.skipped or r.undo else
                          "Nothing to use in it" if r.rows else "It words nothing differently",
                          " ".join(text))
        if n:
            self.reworded.add_action(button("Next", "secondary", self._next_wording))
            self.reworded.add_action(button("Use all", "", self.use_all))
        if r.undo:
            self.reworded.add_action(button("Put all mine back", "", self.put_all_back))
        self.reworded.add_action(button("Discard" if n else "Close", "link", self.end_review))
        show_now(self.reworded)

    def _look_again(self) -> None:
        if self.review is not None:
            self.review.look(self.s)
            self._show_review()

    def _next_wording(self) -> None:
        """On to the next student with something to decide, below this one first."""
        if self.review is None or not self.review.rows:
            return
        keys = self.s.keys
        at = keys.index(self.key)
        order = {k: i for i, k in enumerate(keys[at + 1:] + keys[:at + 1])}
        nxt = min(self.review.rows, key=lambda r: (not r.can, order[r.key]))
        self.go_to(nxt.key)
        self._show_wording(bring=True)

    def use_all(self) -> None:
        self.review.undo += ag.take_in(self.s, self.review.rows)
        self._after_many()

    def put_all_back(self) -> None:
        ag.undo(self.s, self.review.undo)
        self.review.undo = []
        self._after_many()

    def _after_many(self) -> None:
        self._look_again()
        self.show_student()
        self.refresh_list()
        self.save_timer.start()

    def end_review(self) -> None:
        self.review = None
        self._show_review()
        self.refresh_list()
        self._show_wording()
        self.assist_changed.emit()

    # ---- the cards under the notes ----
    def _target(self) -> str:
        if self.s.group_of(self.key) is None:
            return ag.NOTE
        return ag.GROUP_NOTE if self.scope == GROUP else ag.OWN_NOTE

    def _waiting_here(self) -> list[tuple[ag.Reworded, bool]]:
        """(what to show, whether it's from a grade file) for who is open."""
        out, who = [], ag.subject(self.s, self.key)
        if who in self.wordings:
            to = self._target()
            row = ag.Reworded(self.key, self.s.name_of(self.key), to,
                              ag.note_of(self.s, self.key, to).strip(), self.wordings[who][1])
            if row.was == row.now:
                row.differs.append("It's the same as your note.")
            out.append((row, False))
        return out + [(r, True) for r in self._rows_here()]

    def _show_wording(self, bring: bool = False) -> None:
        """Draw the cards again if what they say has changed. One being edited stays."""
        here = self._waiting_here()
        back = self._can_go_back()
        now = (self.key, repr(here), back)
        if now != self._cards_for:
            self._cards_for = now
            clear(self.wording_lay)
            self.cards = []
            for row, from_file in here:
                card = WordingCard(row, self._card_title(row))
                card.use.connect(lambda t, r=row, f=from_file: self.use_wording(r, t, f))
                card.keep.connect(lambda r=row, f=from_file: self.keep_mine(r, f))
                self.wording_lay.addWidget(card)
                self.cards.append(card)
            if back:
                self.wording_lay.addWidget(label("The suggested wording is in.", "muted",
                                                 wrap=True))
                self.wording_lay.addLayout(hbox(button("Put mine back", "link", self.put_back),
                                                None))
            self.wording.setVisible(bool(here or back))
            show_now(self.wording)
        if bring and self.cards:
            QTimer.singleShot(0, self._bring_card)

    def _bring_card(self) -> None:
        if self.cards:
            self.score_w.ensureWidgetVisible(self.cards[0], 0, 8)
            self.area.ensureWidgetVisible(self.cards[0], 0, 24)    # the page scrolls too

    def _card_title(self, row) -> str:
        return "For the group comment" if row.target == ag.GROUP_NOTE else \
            f"For {row.name} only" if row.target == ag.OWN_NOTE else "For your note"

    def use_wording(self, row: ag.Reworded, text: str, from_file: bool) -> None:
        """Into the note as if typed: Ctrl+Z there takes it out again."""
        s, who = self.s, ag.subject(self.s, self.key)
        before = []
        if text != ag.note_of(s, self.key, row.target):
            before.append((self.key, row.target, ag.note_of(s, self.key, row.target)))
        if row.codes:
            before += ag.take_in(s, [ag.Reworded(row.key, row.name, row.target, row.was, row.was,
                                                 row.codes)])
        self.used[who] = (before, row.target, text)
        if from_file:                              # edited, it would be suggested again
            self.review.skipped.add((row.key, row.target))
        else:
            self.wordings.pop(who, None)
        box = self.own_note if row.target == ag.OWN_NOTE else self.note
        if box.toPlainText() != text:
            at = QTextCursor(box.document())
            at.select(QTextCursor.Document)
            at.insertText(text)
        self._decided(from_file)

    def keep_mine(self, row: ag.Reworded, from_file: bool) -> None:
        if from_file:
            self.review.skipped.add((row.key, row.target))
        else:
            self.wordings.pop(ag.subject(self.s, self.key), None)
        self._decided(from_file)

    def _decided(self, from_file: bool) -> None:
        self._look_again()
        self.changed()
        self._show_wording()
        if from_file and not self._rows_here():
            self._next_wording()

    def _can_go_back(self) -> bool:
        used = self.used.get(ag.subject(self.s, self.key))
        return used is not None and ag.note_of(self.s, self.key, used[1]) == used[2]

    def put_back(self) -> None:
        ag.undo(self.s, self.used.pop(ag.subject(self.s, self.key))[0])
        self.show_student()
        self.changed()

    def wording_text(self, key: str) -> str:
        """For the list of students."""
        s = self.s
        g = s.group_of(key)
        rows = self.review.rows if self.review else []
        new = ag.subject(s, key) in self.wordings if self.wordings else False
        new = new or any(r.can and (r.key == key or (r.target == ag.GROUP_NOTE and g and
                                                     r.key in g.members)) for r in rows)
        return "New wording" if new else ""

    # ---- room for the panel ----
    def beside(self, on: bool) -> None:
        self.panel_open = on
        self.fit()

    def resizeEvent(self, ev) -> None:             # noqa: N802 (Qt name)
        super().resizeEvent(ev)
        self.fit()

    def fit(self) -> None:
        """With the panel open and too little room, the rubric and the score stay and a
        drop-down picks the student. The user's own choice of panes isn't touched."""
        if self.s is None:
            return
        need = ROOM[self.layout_now]
        if self.layout_now == "columns" and (not self.session.settings.grade_files_open
                                             or self.files_window is not None):
            need -= COLUMN_FILES
        compact = self.panel_open and self.width() < need and not self.picking
        if compact == self.compact:
            return
        self.compact = compact
        self.students_w.setVisible(not compact)
        self.who_bar.setVisible(compact)
        self.summary_here = False
        self.refresh_summary()
        self._show_files_pane()

    def _files_make_way(self) -> bool:
        return self.compact and self.layout_now == "columns" and self.files_window is None

    def _show_who(self) -> None:
        """The drop-down, for the list as it is now."""
        if self.who_box.count() != len(self.s.keys):
            self.who_box.clear()
            self.who_box.addItems([""] * len(self.s.keys))
        for i, key in enumerate(self.s.keys):
            state = "Done" if is_done(self.s, key) else ""
            mark = " · ".join(x for x in (state, self.wording_text(key)) if x)
            self.who_box.setItemText(i, self.s.name_of(key) + (f"  ·  {mark}" if mark else ""))
        if self.key in self.s.keys:
            self.who_box.setCurrentIndex(self.s.keys.index(self.key))
        self.who_count.setText(self.progress_text.text())
