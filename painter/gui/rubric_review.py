"""A model's version of a rubric, being looked at in the editor: what is still to
decide, what the outline marks, and the card that spells out one row's changes.

It never changes the rubric. The editor asks for the document that accepting something
makes, and takes it as it takes any other edit, so Undo covers it. Which changes are
left is worked out again after every edit: one that is undone is suggested again.
"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from painter.gui.chat_text import as_typed
from painter.gui.rubric_outline import Suggestion, rows_of
from painter.gui.widgets import Card, button, hbox, label
from painter.rubric.compare import GONE, MOVED, NEW, Accepted, Change, Comparison


class Review:
    """source: (conversation, exchange, file) ids of the answer it comes from."""

    def __init__(self, source: tuple, proposed: dict, base: dict | None):
        self.source, self.proposed, self.base = source, proposed, base
        self.dismissed: set[tuple] = set()
        self.made: dict[tuple, tuple] = {}         # where what was accepted went

    def look(self, doc: dict, locked: bool) -> None:
        """Compare it with the rubric as it is now."""
        self.base = self.base or doc               # given none: it is judged against this
        there = rows_of(doc)
        self.made = {k: at for k, at in self.made.items() if at in there}     # not if undone
        self.compared = c = Comparison(doc, self.proposed, self.base, locked, self.made)
        self.left = [x for x in c.changes if x.key not in self.dismissed]
        seen = c.preview([x.key for x in self.left])
        self.shown = seen.doc
        self.rows: dict[tuple, list[Change]] = {}
        for x in self.left:
            self.rows.setdefault(seen.made.get(x.key, x.where), []).append(x)

    @property
    def open_ones(self) -> list[Change]:
        """Those that can be accepted."""
        return [x for x in self.left if not x.blocked]

    def notes(self) -> dict[tuple, Suggestion]:
        out = {}
        for where, changes in self.rows.items():
            tip = "\n".join(t for x in changes for t in (*x.lines, x.blocked) if t)
            first = next((x for x in changes if x.kind in (GONE, MOVED)), changes[0])
            out[where] = Suggestion(first.mark, tip, any(not x.blocked for x in changes),
                                    first.kind in (GONE, MOVED) and not first.blocked)
        return out

    def keys(self, where: tuple | None = None) -> list[tuple]:
        """What accepting a row, or everything, takes in."""
        changes = self.open_ones if where is None else self.rows.get(tuple(where), [])
        return [x.key for x in changes]

    def accept(self, where: tuple | None = None) -> Accepted:
        got = self.compared.accept(self.keys(where))
        self.made.update({k: at for k, at in got.made.items() if k[0] == NEW})
        return got

    def dismiss(self, where: tuple) -> None:
        """What a change would bring along is dismissed with it."""
        for x in self.rows.get(tuple(where), []):
            self.dismissed |= {x.key, *x.brings}

    def after(self, where: tuple, order: list[tuple]) -> list[tuple]:
        """The changes to come to after deciding a row: those below it in the outline
        (order: its rows), then those above. Known by key, as numbers may change."""
        rows = [w for w in order if w in self.rows]
        i = rows.index(where) if where in rows else -1
        return [x.key for w in rows[i + 1:] + rows[:max(i, 0)] for x in self.rows[w]]

    def row_of(self, keys: list[tuple]) -> tuple | None:
        """The row of the first of these still to decide: one that can be accepted, if
        there is any."""
        at = {x.key: (w, not x.blocked) for w, xs in self.rows.items() for x in xs}
        left = [at[k] for k in keys if k in at]
        return next((w for w, can in left if can), left[0][0] if left else None)

    def words(self) -> tuple[str, str, str]:
        """(kind, title, text) for the line above the outline."""
        n, held = len(self.open_ones), len(self.left) - len(self.open_ones)
        rest = f"{held} more can't be accepted; its row says why. " if held == 1 else \
            f"{held} more can't be accepted; their rows say why. " if held else ""
        if n:
            warning = self.compared.warning
            return ("attention", f"The model suggests {n} change{'s' * (n != 1)}",
                    f"{warning + ' ' if warning else ''}{rest}Nothing changes in your rubric "
                    "until you accept it.")
        if held or self.dismissed:
            return "info", "Nothing left to accept", rest.strip()
        return "ok", "Your rubric has everything the model suggested", \
            "Undo takes back what you accepted."


class SuggestionCard(Card):
    """One row's changes, spelled out, above its form."""
    accept = Signal()
    dismiss = Signal()

    def __init__(self, changes: list[Change]):
        super().__init__("primary", padding=14)
        self.body.addWidget(label("The model suggests", "h2"))
        for x in changes:
            for line in x.lines:
                self.body.addWidget(as_typed(line))
            if x.blocked:
                self.body.addWidget(as_typed(f"Can't be accepted: {x.blocked}", "muted"))
        self.yes = button("Accept", "primary", lambda: self.accept.emit())
        self.yes.setEnabled(any(not x.blocked for x in changes))
        self.no = button("Dismiss", "", lambda: self.dismiss.emit())
        self.body.addLayout(hbox(self.yes, self.no, None))


class OnlySuggested(QWidget):
    """Stands where a form would be, for a row that isn't in the rubric yet."""
    changed = Signal(str, object)
    action = Signal(str)

    def show_problems(self, problems) -> None:
        pass
