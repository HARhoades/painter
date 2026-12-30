"""After posting: the model conversations about grades Canvas has confirmed, and the
offer to put them on the deletion list. It deletes nothing itself."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QVBoxLayout

from painter.errors import PainterError
from painter.gui.chat_text import as_typed
from painter.gui.widgets import Card, button, clear, hbox, label, plain, show_now
from painter.llm.conversation import now
from painter.services.ai_grading import finished


class FinishedChats(Card):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.asked: set[int] = set()               # posts already answered: their numbers
        self.boxes: list[tuple[QCheckBox, list[str]]] = []
        self.inside = QVBoxLayout()
        self.body.addLayout(self.inside)
        self.hide()

    def show_for(self, job, res) -> None:
        self.hide()
        if job is None or job.number in self.asked:
            return
        plans = job.plans.plans if job.plans is not None else []
        files = [p.source.path for p in plans] or job.files
        there = {(p.assignment["id"], it.user_id) for p in plans for it in p.items
                 if not it.fields}                 # Canvas had these as they are
        s = self.win.session
        got = finished(s.chats.list(), res.rows, files, there, s.grades_root)
        if not got:
            return
        self._clear()
        self.job = job
        self.inside.addWidget(label("Add finished conversations to the deletion list?", "h2"))
        self.inside.addWidget(label("You talked with a model about grades that are now on "
                                    "Canvas. Nothing is deleted until you do it in the list.",
                                    "muted", wrap=True))
        n = len(got.students)
        if n:
            self._box(f"{n} conversation{'s' * (n != 1)} about students whose grades are "
                      "confirmed", got.students, True)
        for chat_id, name, whole in got.sections:
            self._box(f"“{name}”" + ("" if whole else ": not everyone in it is confirmed yet"),
                      [chat_id], whole)
        self.yes = button("Add to the list", "secondary", self.add)
        self.inside.addLayout(hbox(self.yes, button("Not now", "link", self.not_now), None))
        self._count()
        show_now(self)
        self.show()

    def _box(self, text: str, ids: list[str], on: bool) -> None:
        box = QCheckBox(plain(text))
        box.setChecked(on)
        box.toggled.connect(lambda _: self._count())
        self.inside.addWidget(box)
        self.boxes.append((box, ids))

    def _clear(self) -> None:
        clear(self.inside)
        self.boxes = []

    def _count(self) -> None:
        self.yes.setEnabled(any(b.isChecked() for b, _ in self.boxes))

    def not_now(self) -> None:
        self.asked.add(self.job.number)
        self.hide()

    def add(self) -> None:
        ask, at, bad = self.win.views["ask_model"], now(), []
        ids = [i for b, some in self.boxes if b.isChecked() for i in some]
        for i in ids:
            try:
                self.win.session.chats.mark(i, at)
                ask.pane.listed(i, at)             # it may be open
            except (PainterError, OSError) as exc:
                bad.append(str(exc))
        ask.refresh()
        self.asked.add(self.job.number)
        self._clear()
        n = len(ids) - len(bad)
        self.inside.addWidget(label(f"{n} conversation{'s' * (n != 1)} added to the deletion "
                                    "list", "h2"))
        for text in bad:
            self.inside.addWidget(as_typed(text, "muted"))
        self.inside.addLayout(hbox(button("Open the deletion list", "link", lambda: self.win.go(
            "ask_model", deletion=True)), None))
        show_now(self)
