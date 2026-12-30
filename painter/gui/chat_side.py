"""Beside a conversation: which model, what it gets, and how much that is."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from painter.gui.chat_text import SentDialog, as_typed, when
from painter.gui.style import PAINTER
from painter.gui.widgets import Card, Pill, button, clear, hbox, label, plain, show_now
from painter.llm import conversation as cv
from painter.services import ai_categories as cats
from painter.services import ai_chat as chat
from painter.services import ai_replies as replies
from painter.services import ai_sources as src

SENT_TIP = ("The whole conversation goes again with each message, so this grows faster than "
            "what you write. Leaving files or messages out, or starting fresh, keeps it down.")


class Meter(QWidget):
    """How full the context window would be, with a mark at 80%."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(18)
        self.context = cv.Context(0, None)
        self.setAccessibleName("Context window")

    def sizeHint(self):                            # noqa: N802
        return QSize(200, 18)

    def set(self, context: cv.Context) -> None:
        self.context = context
        self.setVisible(context.share is not None)
        self.update()

    def paintEvent(self, _):                       # noqa: N802
        c = self.context
        if c.share is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bar = QRectF(1, 5, self.width() - 2, 9)
        p.setPen(QPen(QColor(PAINTER.field_border), 1))
        p.setBrush(QColor(PAINTER.well))
        p.drawRoundedRect(bar, 4, 4)
        colour = PAINTER.highlight if c.over else PAINTER.primary if c.high else PAINTER.secondary
        full = QRectF(bar)
        full.setWidth(max(bar.width() * min(c.share, 1), 4))
        p.setBrush(QColor(colour))
        p.drawRoundedRect(full, 4, 4)
        x = bar.x() + bar.width() * cv.WARN_AT
        p.setPen(QPen(QColor(PAINTER.ink), 2))
        p.drawLine(int(x), 1, int(x), 17)


class LeaveOutDialog(QDialog):
    """Choose which older messages stop going with new ones."""

    def __init__(self, parent, conv: cv.Conversation):
        super().__init__(parent)
        self.setWindowTitle("Leave out older messages")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Ticked messages, with their answers, go with your next one. Files "
                            "are separate: untick those beside the conversation.", "muted",
                            wrap=True))
        self.list = QListWidget()
        for x in conv.exchanges:
            size = cv.estimate_text(x.text) + (cv.estimate_text(x.answer.text) if x.answer else 0)
            it = QListWidgetItem(f"{when(x.at)} · {cv.title_from(x.text)} · about {size:,} tokens")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if x.included else Qt.Unchecked)
            it.setData(Qt.UserRole, x.id)
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        lay.addLayout(hbox(None, button("Cancel", "", self.reject),
                           button("Done", "primary", self.accept)))

    def kept(self) -> set[str]:
        items = [self.list.item(i) for i in range(self.list.count())]
        return {i.data(Qt.UserRole) for i in items if i.checkState() == Qt.Checked}


class ChatSide(QWidget):
    """width None: as wide as what it's in (the side panel, gui/model_panel.py)."""

    def __init__(self, pane, open_settings, width: int | None = 272):
        super().__init__()
        self.pane, self.open_settings = pane, open_settings
        self.dialog = None
        if width is not None:
            self.setFixedWidth(width)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(self._model_card())
        self.gets = Card(padding=14)
        self.gets.body.addWidget(label("What the model gets", "h2"))
        self.files = QVBoxLayout()
        self.files.setSpacing(8)
        self.gets.body.addLayout(self.files)
        self.no_files = label("Your messages. No files yet.", "muted", wrap=True)
        self.gets.body.addWidget(self.no_files)
        self.course_btn = button("Add from your course…", "link", self.pane.from_course,
                                 "A grade file, the class list, or submissions you downloaded")
        self.gets.body.addLayout(hbox(self.course_btn, None))
        self.see_btn = button("See what will be sent", "link", self.see)
        self.gets.body.addLayout(hbox(self.see_btn, None))
        lay.addWidget(self.gets)
        lay.addWidget(self._size_card())
        lay.addStretch(1)
        pane.changed.connect(self.refresh)

    def _model_card(self) -> Card:
        card = Card(padding=14)
        card.body.addWidget(label("Model", "h2"))
        self.picker = QComboBox()
        self.picker.setAccessibleName("Model")
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.picker.setMinimumContentsLength(12)
        self.picker.activated.connect(self._picked)
        card.body.addWidget(self.picker)
        self.pill = Pill()
        card.body.addLayout(hbox(self.pill, None))
        self.setup = button("Set up a model", "secondary", lambda: self.open_settings())
        card.body.addWidget(self.setup)
        return card

    def _size_card(self) -> Card:
        card = Card(padding=14)
        card.body.addWidget(label("Next message", "h2"))
        self.size = label("", wrap=True)
        card.body.addWidget(self.size)
        self.meter = Meter()
        card.body.addWidget(self.meter)
        self.warning = Pill("check", "")
        card.body.addLayout(hbox(self.warning, None))
        self.size_link = button("Set the model's size", "link", lambda: self.open_settings(),
                                "With its context window known, Painter warns before it's full")
        card.body.addLayout(hbox(self.size_link, None))
        self.fewer_btn = button("Leave out older messages…", "", self.leave_out)
        self.fresh_btn = button("Start fresh", "", self.pane.start_fresh,
                                "A new conversation with the ticked files; this one is kept")
        card.body.addWidget(self.fewer_btn)
        card.body.addWidget(self.fresh_btn)
        self.totals = label("", "muted", wrap=True)
        self.totals.setToolTip(SENT_TIP)
        card.body.addWidget(self.totals)
        return card

    # ---- showing ----
    def refresh(self) -> None:
        self._show_models()
        self._show_files()
        self._show_size()
        self.pane.refresh()

    def _show_models(self) -> None:
        pane, pick = self.pane, self.picker
        pairs = chat.choices(pane.session.settings)
        marked = pane.conv.student_info
        pick.blockSignals(True)
        pick.clear()
        pick.addItem("Choose a model", None)
        for conn, model in pairs:
            ok = chat.may_send(conn, model, marked)
            pick.addItem(f"{model.shown} ({conn.name})" + ("" if ok else " · not approved for PII"),
                         (conn.id, model.name))
            if not ok:
                pick.model().item(pick.count() - 1).setEnabled(False)
        at = 0
        if pane.model:
            here = (pane.model[0].id, pane.model[1].name)
            at = next((i for i in range(pick.count()) if pick.itemData(i) and
                       tuple(pick.itemData(i)) == here), 0)
        pick.setCurrentIndex(at)
        pick.setToolTip(pick.currentText() if at else "")
        pick.blockSignals(False)
        pick.setVisible(bool(pairs))
        self.setup.setVisible(not pairs)
        self.pill.setVisible(pane.model is not None)
        if pane.model:
            yes = pane.model[0].approved(pane.model[1])
            self.pill.set("ok" if yes else "cached",
                          "Approved for PII" if yes else "Not approved for PII")

    def _picked(self, index: int) -> None:
        data = self.picker.itemData(index)
        self.pane.choose(chat.pick(self.pane.session.settings, *data) if data else None)

    def _show_files(self) -> None:
        clear(self.files)
        conv, model = self.pane.conv, self.pane.model
        waiting = {f.id for f in conv.waiting}
        found = replies.versions(conv)
        newest = len({x.id for x, _ in found})
        replaced = replies.trim(conv).skip
        latest = {f.role: f.id for f in conv.files if f.auto}
        stale = {f.id for f in conv.files if f.auto and latest[f.role] != f.id}
        rows = [self._file(f, f.id in waiting, model[1] if model else None, f.id in replaced)
                for f in conv.files if f.id not in stale]
        rows += [self._newest(newest)] if newest else []
        more = self.pane.assist.more if self.pane.assist else []
        offered = {x.role for x in more}
        rows += [self._missing(i) for i in cats.missing(conv)
                 if not (i.optional and newest) and i.role not in offered]
        there = {f.role for f in conv.files}
        rows += [self._more(x) for x in more if x.again or x.role not in there]
        self.course_btn.setVisible(self.pane.assist is None)
        for w in rows:
            self.files.addWidget(w)
            show_now(w)
            w.show()
        self.no_files.setVisible(not rows)

    def _newest(self, n: int) -> QWidget:
        """The versions the model has written: the newest alone, or all of them."""
        only = self.pane.conv.newest_only
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        grades = replies.versions(self.pane.conv)[-1][1].grades
        tick = QCheckBox(f"Newest {'grade file' if grades else 'rubric'} only")
        tick.setToolTip("Ticked: earlier versions the model wrote aren't sent again. They stay "
                        "in the conversation.")
        tick.setChecked(only)
        tick.toggled.connect(self.pane.set_newest_only)
        lay.addWidget(tick)
        lay.addWidget(label("One version so far" if n == 1 else
                            f"Version {n}; earlier ones are left out" if only else
                            f"All {n} versions are sent", "muted", wrap=True))
        return w

    @staticmethod
    def _more(x) -> QWidget:
        """Something the screen beside the conversation can add, if you want it."""
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        lay.addWidget(label(f"○ {x.title}", wrap=True))
        lay.addLayout(hbox(button(x.link, "link", lambda: x.add()), None,
                           margins=(16, 0, 0, 0)))
        return w

    def _missing(self, i) -> QWidget:
        """An input the category expects and doesn't have: pointed out, not required."""
        pane = self.pane
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        lay.addWidget(label(f"○ {i.title}" + (" (optional)" if i.optional else ""), wrap=True))
        if i.role == cats.FORMAT:
            links = [button("Add it", "link", pane.add_format)]
        else:
            if i.role == cats.GRADED:
                lay.addLayout(hbox(button("From your course…", "link", pane.from_course), None,
                                   margins=(16, 0, 0, 0)))
                return w
            here = pane.session.canvas is not None and pane.session.course is not None
            links = [button("From Canvas…", "link", pane.pick_assignment,
                            "" if here else "Connect to Canvas and choose a course first")
                     if i.role == cats.INSTRUCTIONS else
                     button("From your rubrics…", "link", pane.pick_rubric),
                     button("From a file…", "link", lambda: pane.add_input(i.role))]
            links[0].setEnabled(here or i.role != cats.INSTRUCTIONS)
        lay.addLayout(hbox(*links, None, margins=(16, 0, 0, 0)))
        return w

    def _file(self, f: cv.Attachment, new: bool, model, replaced: bool = False) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        tick = QCheckBox(plain(f.name if len(f.name) <= 30 else f.name[:27] + "…"))
        tick.setToolTip(f"{f.name}\nTicked: goes with every message")
        tick.setAccessibleName(f"Send {f.name}")
        tick.setChecked(f.included)
        tick.setEnabled(bool(f.text or f.data))
        tick.toggled.connect(lambda on: self.pane.tick(f, on))
        take = button("✕", "icon", lambda: self.pane.drop_file(f), "Remove this file") \
            if new and not (f.auto and f.role != cats.FORMAT) else None
        lay.addLayout(hbox(tick, None, take) if take else hbox(tick, None))
        notes = [f"about {f.tokens:,} tokens"]
        if not (f.text or f.data):
            notes = ["its contents are missing"]
        elif f.included and model and f.part(model) is None:
            notes = ["this model can't read it"]
        elif replaced:
            notes = ["left out: there is a newer version"]
        role = {i.role: i.title for i in cats.category("rubric").inputs}.get(f.role)
        if role and f.role != cats.FORMAT and not f.name.startswith("Instructions"):
            notes.insert(0, role.lower().removeprefix("an "))
        if f.student_info:
            notes.append("student information")
        lay.addWidget(as_typed(" · ".join(notes), "muted"))
        if f.included and src.changed(f):
            lay.addLayout(hbox(label("Changed on disk since", "muted"),
                               button("Use the new one", "link", lambda: self.pane.renew(f)),
                               None))
        return w

    def _show_size(self) -> None:
        pane = self.pane
        c = pane.context()
        about = f"About {c.tokens:,} tokens"
        self.size.setText("Nothing to send yet" if not c.tokens else f"{about} of {c.window:,}" + (
            f", with {c.reply:,} kept free for the answer" if c.reply else "")
            if c.window else about)
        self.size_link.setVisible(pane.model is not None and not c.window)
        self.meter.set(c)
        self.meter.setAccessibleDescription(f"{c.share:.0%} full" if c.share is not None else "")
        if c.high:
            self.warning.set("bad" if c.over else "check", "More than it can take in" if c.over
                             else f"{int(c.share * 100)}% of its context window")
        self.warning.setVisible(c.high)
        self.fewer_btn.setVisible(c.high and bool(pane.conv.exchanges))
        self.fresh_btn.setVisible(c.high and bool(pane.conv.exchanges))
        for b in (self.fewer_btn, self.fresh_btn):
            b.setEnabled(not pane.busy_here)
        sent, received, reported = pane.conv.totals
        self.totals.setVisible(bool(sent))
        by = pane.conv.by_model
        self.totals.setToolTip(SENT_TIP + "".join(
            f"\n{name}: {s:,} sent, {r:,} received" for name, (s, r) in by.items()
            if len(by) > 1))
        self.totals.setText(f"This conversation so far: {'' if reported else 'about '}{sent:,} "
                            f"sent, {received:,} received.")

    # ---- the two dialogs ----
    def request_text(self) -> tuple[str, str]:
        """(everything the next message would send, how much that is)."""
        pane = self.pane
        pane.catch_up()
        c = pane.context()
        head = f"Model: {pane.model[1].shown}, at {pane.model[0].address}\n\n" if pane.model \
            else "No model chosen yet.\n\n"
        return (head + chat.request_text(pane.conv, pane.model[1] if pane.model else None,
                                         pane.box.toPlainText()),
                f"About {c.tokens:,} tokens")

    def see(self) -> None:
        self.dialog = SentDialog(self, *self.request_text())
        self.dialog.open()

    def leave_out(self) -> None:
        self.dialog = d = LeaveOutDialog(self, self.pane.conv)

        def done():
            keep = d.kept()
            for x in self.pane.conv.exchanges:
                if x.included != (x.id in keep):
                    self.pane.leave_out(x, x.id not in keep)
        d.accepted.connect(done)
        d.open()
