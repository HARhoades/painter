"""The inputs a question card is made of, one per field kind (quiz.fields.KINDS).

Each is a FieldWidget: value() / set_value(v), and `edited` when the user
changes it (never when set_value fills it in). Forms are generated from a
type's FIELDS, so a new type needs at most one new widget kind here.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDate, QDateTime, QTime, Qt, QUrl, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QImage, QKeySequence, QPixmap, QShortcut, QTextCharFormat,
    QTextCursor, QTextFormat, QTextImageFormat, QTextListFormat,
)
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFrame,
    QInputDialog, QLineEdit, QMenu, QPlainTextEdit, QSpinBox, QTextEdit, QTimeEdit, QVBoxLayout,
    QWidget,
)

from painter.gui.rich_text import doc_to_html, image_html, is_simple_html
from painter.gui.widgets import button, hbox, label, restyle
from painter.storage.quizlib import add_media

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.gif *.webp *.svg *.bmp)"
# Text colours dark enough to read on white (contrast 4.5:1 or more), and light
# highlights that black text stays readable on.
TEXT_COLOURS = (("Red", "#C62828"), ("Orange", "#B34700"), ("Green", "#2E7D32"),
                ("Blue", "#1565C0"), ("Purple", "#6A1B9A"), ("Grey", "#555555"))
HIGHLIGHTS = (("Yellow", "#FFF176"), ("Green", "#C5E1A5"), ("Blue", "#B3E5FC"),
              ("Pink", "#F8BBD0"), ("Orange", "#FFCC80"))
MAX_IMAGE_WIDTH = 600           # wider images are shown (and sent) at this width


def media_folder(widget: QWidget) -> Path | None:
    """The draft folder of the form a widget sits in (its media_folder), if any."""
    w = widget
    while w is not None:
        folder = getattr(w, "media_folder", None)
        if folder is not None:
            return Path(folder)
        w = w.parentWidget()
    return None


def ask_colour(parent, start: str) -> str | None:
    """Another colour, as #rrggbb, or None. Tests replace it."""
    c = QColorDialog.getColor(QColor(start or "#000000"), parent, "Choose a colour")
    return c.name() if c.isValid() else None


def swatch(colour: str) -> QIcon:
    pix = QPixmap(14, 14)
    pix.fill(QColor(colour))
    return QIcon(pix)


def ask_image(parent, start: Path) -> tuple[Path, str] | None:
    """The image file to insert and its alt text, or None. Tests replace it."""
    path, _ = QFileDialog.getOpenFileName(parent, "Insert an image", str(start), IMAGE_FILTER)
    if not path:
        return None
    alt, ok = QInputDialog.getText(
        parent, "Describe the image",
        "Alt text: what a screen reader says in place of the image.\n"
        "Leave empty only if the image is decoration.")
    return (Path(path), alt.strip()) if ok else None


class FieldWidget(QWidget):
    edited = Signal()

    def value(self):                               # pragma: no cover - overridden
        raise NotImplementedError

    def set_value(self, value) -> None:            # pragma: no cover - overridden
        raise NotImplementedError


# ---- rich text --------------------------------------------------------------
class RichField(FieldWidget):
    """Rich text for simple HTML; the HTML source otherwise, so nothing is lost.
    The stored HTML only changes when the user changes the text."""

    ask_image = staticmethod(ask_image)
    ask_colour = staticmethod(ask_colour)

    def __init__(self, name: str, compact: bool = False):
        super().__init__()
        self._html, self._loading, self._base = "", False, None
        self.rich = QTextEdit()
        self.rich.setAccessibleName(name)
        self.rich.setTabChangesFocus(True)
        self.source = QPlainTextEdit()
        self.source.setAccessibleName(f"{name} (HTML)")
        self.source.setObjectName("comment")
        self.source.setTabChangesFocus(True)
        self._heights = (52, 90) if compact else (96, 220)
        for ed in (self.rich, self.source):
            ed.setMinimumHeight(self._heights[0])
            ed.setMaximumHeight(self._heights[1])
        self.rich.setObjectName("comment")
        self.rich.textChanged.connect(self._rich_changed)
        self.source.textChanged.connect(self._source_changed)
        self.tools = self._toolbar(compact)
        self.note = label("", "muted", wrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for w in (self.tools, self.rich, self.source, self.note):
            lay.addWidget(w)
        self._mode(rich=True)

    def _toolbar(self, compact: bool) -> QWidget:
        bar = QWidget()
        acts = [("B", "Bold (Ctrl+B)", self._bold), ("I", "Italic (Ctrl+I)", self._italic),
                ("U", "Underline (Ctrl+U)", self._underline),
                ("x₂", "Subscript", lambda: self._valign(QTextCharFormat.AlignSubScript)),
                ("x²", "Superscript", lambda: self._valign(QTextCharFormat.AlignSuperScript))]
        if not compact:
            acts += [("• List", "Bulleted list", lambda: self._list(QTextListFormat.ListDisc)),
                     ("1. List", "Numbered list", lambda: self._list(QTextListFormat.ListDecimal))]
        acts.append(("＋ Image", "Insert an image", self.insert_image))
        btns = [button(t, "icon", slot, tip) for t, tip, slot in acts]
        self.colour_btn = self._colour_button("A", "Text colour", TEXT_COLOURS,
                                              QTextFormat.ForegroundBrush, "No colour")
        self.highlight_btn = self._colour_button("▮ Highlight", "Highlight", HIGHLIGHTS,
                                                 QTextFormat.BackgroundBrush, "No highlight")
        btns[-1:-1] = [self.colour_btn, self.highlight_btn]
        self.image_btn = btns[-1]
        self.html_btn = button("HTML", "icon", self._toggle_source, "Edit the HTML source")
        for b in btns + [self.html_btn]:
            b.setAccessibleName(b.toolTip())
            b.setFocusPolicy(Qt.NoFocus)        # Tab goes from field to field, not tool to tool
        bar.setLayout(hbox(*btns, None, self.html_btn, spacing=4))
        for key, fn in (("Ctrl+B", self._bold), ("Ctrl+I", self._italic),
                        ("Ctrl+U", self._underline)):
            QShortcut(QKeySequence(key), self.rich, fn, context=Qt.WidgetShortcut)
        return bar

    def _colour_button(self, text: str, tip: str, colours, prop, none: str):
        """A button with a menu: the colours, "none" and another colour…"""
        b = button(text, "icon", None, tip)
        if prop == QTextFormat.ForegroundBrush:
            b.setStyleSheet("QPushButton { color: #C62828; font-weight: 700; }")
        menu = QMenu(b)
        for name, colour in colours:
            menu.addAction(swatch(colour), name,
                           lambda c=colour, p=prop: self.set_colour(p, c))
        menu.addSeparator()
        menu.addAction(none, lambda p=prop: self.set_colour(p, None))
        menu.addAction("Other colour…", lambda p=prop: self._other_colour(p))
        b.setMenu(menu)
        return b

    def set_colour(self, prop, colour: str | None) -> None:
        """Colour (or highlight) the selection, or what is typed next; None clears it."""
        if colour is not None:
            f = QTextCharFormat()
            f.setProperty(prop, QBrush(QColor(colour)))
            self._merge(f)
            return
        cur = self.rich.textCursor()
        if cur.hasSelection():
            self._clear(cur, prop)
        else:                                  # (with a selection this would format it all)
            typing = QTextCharFormat(self.rich.currentCharFormat())
            typing.clearProperty(prop)
            self.rich.setCurrentCharFormat(typing)
        self.rich.setFocus()

    def _clear(self, cur, prop) -> None:
        """Take one property off each character in the selection, leaving the
        rest of its format (bold, italics, the other colour) as it was."""
        lo, hi = cur.selectionStart(), cur.selectionEnd()
        edit = QTextCursor(self.rich.document())
        edit.beginEditBlock()
        for pos in range(lo, hi):
            edit.setPosition(pos)
            edit.setPosition(pos + 1, QTextCursor.KeepAnchor)
            fmt = edit.charFormat()
            if fmt.hasProperty(prop) and not fmt.isImageFormat():
                fmt.clearProperty(prop)
                edit.setCharFormat(fmt)
        edit.endEditBlock()

    def _other_colour(self, prop) -> None:
        colour = self.ask_colour(self, "")
        if colour:
            self.set_colour(prop, colour)

    # formatting
    def _merge(self, fmt: QTextCharFormat):
        self.rich.mergeCurrentCharFormat(fmt)
        self.rich.setFocus()

    def _bold(self):
        f = QTextCharFormat()
        f.setFontWeight(QFont.Normal if self.rich.fontWeight() >= QFont.DemiBold else QFont.Bold)
        self._merge(f)

    def _italic(self):
        f = QTextCharFormat()
        f.setFontItalic(not self.rich.fontItalic())
        self._merge(f)

    def _underline(self):
        f = QTextCharFormat()
        f.setFontUnderline(not self.rich.fontUnderline())
        self._merge(f)

    def _valign(self, align):
        f = QTextCharFormat()
        cur = self.rich.currentCharFormat().verticalAlignment()
        f.setVerticalAlignment(QTextCharFormat.AlignNormal if cur == align else align)
        self._merge(f)

    def _list(self, style):
        cur = self.rich.textCursor()
        if cur.currentList():
            fmt = cur.blockFormat()
            fmt.setIndent(0)
            cur.currentList().remove(cur.block())
            cur.setBlockFormat(fmt)
        else:
            cur.createList(style)
        self.rich.setFocus()

    # images
    def _ensure_base(self) -> Path | None:
        """Let the editor find media/ images in the draft's folder."""
        folder = media_folder(self)
        if folder is not None and folder != self._base:
            self._base = folder
            self.rich.document().setBaseUrl(QUrl.fromLocalFile(str(folder) + "/"))
            if "<img" in self._html:
                self._loading = True
                self.rich.setHtml(self._html if is_simple_html(self._html) else "")
                self._loading = False
        return folder

    def showEvent(self, e):                       # noqa: N802 (Qt name)
        self._ensure_base()
        self._fit_images()
        super().showEvent(e)

    def _fit_images(self) -> None:
        """Room for images: a box holding one grows (to a limit)."""
        tall = "<img" in self._html
        lo, hi = self._heights
        self.rich.setMinimumHeight(lo * 3 if tall else lo)
        self.rich.setMaximumHeight(hi * 2 if tall else hi)

    def insert_image(self) -> None:
        """Copy an image into the draft's media folder and put it at the cursor."""
        folder = self._ensure_base()
        if folder is None:
            self.note.setText("Images can be added once the quiz is saved in the library.")
            return
        picked = self.ask_image(self, folder)
        if not picked:
            return
        src = add_media(folder, picked[0])
        fmt = QTextImageFormat()
        fmt.setName(src)
        fmt.setProperty(QTextFormat.ImageAltText, picked[1])
        width = QImage(str(folder / src)).width()
        if width > MAX_IMAGE_WIDTH:
            fmt.setWidth(MAX_IMAGE_WIDTH)
        if not self.source.isVisible():
            self.rich.textCursor().insertImage(fmt)
            self.rich.setFocus()
            self._fit_images()
        else:
            self.source.insertPlainText(image_html(fmt))

    # modes and values
    def _mode(self, rich: bool):
        self.rich.setVisible(rich)
        self.source.setVisible(not rich)
        for i in range(self.tools.layout().count() - 1):
            w = self.tools.layout().itemAt(i).widget()
            if w is not None and w not in (self.html_btn, self.image_btn):
                w.setEnabled(rich)
        self.html_btn.setText("HTML" if rich else "Rich text")
        self.html_btn.setToolTip("Edit the HTML source" if rich else "Back to rich text")

    def _toggle_source(self):
        to_rich = self.source.isVisible()
        if to_rich and not is_simple_html(self._html):
            self.note.setText("This text uses HTML the rich-text editor can't show (images "
                              "already in Canvas, tables, links, styles…), so it stays as "
                              "HTML.")
            return
        self.set_value(self._html)
        self._mode(rich=to_rich)
        self.note.setText("")

    def _rich_changed(self):
        if not self._loading:
            self._html = doc_to_html(self.rich.document())
            self.edited.emit()

    def _source_changed(self):
        if not self._loading:
            self._html = self.source.toPlainText()
            self.edited.emit()

    def value(self) -> str:
        return self._html

    def set_value(self, value) -> None:
        self._html = value or ""
        simple = is_simple_html(self._html)
        self._loading = True
        self.rich.setHtml(self._html if simple else "")
        self.source.setPlainText(self._html)
        self._loading = False
        if not simple:
            self._mode(rich=False)
            self.note.setText("Shown as HTML: it uses things the rich-text editor can't "
                              "show (images already in Canvas, tables, links, styles…).")
        elif not self.source.isVisible():
            self.note.setText("")


# ---- simple kinds -----------------------------------------------------------
class TextField(FieldWidget):
    def __init__(self, name: str):
        super().__init__()
        self.edit = QLineEdit()
        self.edit.setAccessibleName(name)
        self.edit.textEdited.connect(lambda _: self.edited.emit())
        self.setLayout(hbox(self.edit))

    def value(self):
        return self.edit.text()

    def set_value(self, value):
        self.edit.setText("" if value is None else str(value))


class BoolField(FieldWidget):
    def __init__(self, name: str):
        super().__init__()
        self.box = QCheckBox(name)
        self.box.clicked.connect(lambda _: self.edited.emit())
        self.setLayout(hbox(self.box, None))

    def value(self):
        return self.box.isChecked()

    def set_value(self, value):
        self.box.setChecked(bool(value))


class EnumField(FieldWidget):
    def __init__(self, name: str, options):
        super().__init__()
        self.combo = QComboBox()
        self.combo.setAccessibleName(name)
        for val, text in options:
            self.combo.addItem(text, val)
        self.combo.activated.connect(lambda _: self.edited.emit())
        self.setLayout(hbox(self.combo, None))

    def value(self):
        return self.combo.currentData()

    def set_value(self, value):
        i = self.combo.findData(value)
        self.combo.setCurrentIndex(max(i, 0))


class TrimmedSpin(QDoubleSpinBox):
    """Shows 2, 2.5 and 2.25 rather than 2.00 and 2.50."""

    def textFromValue(self, value):              # noqa: N802 (Qt name)
        return f"{value:.{self.decimals()}f}".rstrip("0").rstrip(".") or "0"


class NumberField(FieldWidget):
    def __init__(self, name: str, whole: bool = False, lo=0, hi=10000, step=0.5,
                 suffix: str = ""):
        super().__init__()
        self.spin = QSpinBox() if whole else TrimmedSpin()
        if not whole:
            self.spin.setDecimals(2)
            self.spin.setSingleStep(step)
        self.spin.setRange(lo, hi)
        self.spin.setSuffix(suffix)
        self.spin.setAccessibleName(name)
        self.spin.setKeyboardTracking(False)
        self.spin.valueChanged.connect(lambda _: self.edited.emit())
        self.setLayout(hbox(self.spin, None))
        self._whole = whole

    def value(self):
        v = self.spin.value()
        return int(v) if self._whole or float(v).is_integer() else float(v)

    def set_value(self, value):
        self.spin.blockSignals(True)
        self.spin.setValue(value or 0)
        self.spin.blockSignals(False)


class DateTimeField(FieldWidget):
    """A date and time, or none: a tick box, then the date and the time as two
    inputs (local time). The value is the draft's form, UTC text
    ("2026-12-01T05:00:00Z"), or None."""

    DEFAULT_TIME = QTime(23, 59)
    LABEL_WIDTH = 150

    def __init__(self, name: str):
        super().__init__()
        self.on = QCheckBox(name)
        self.on.setMinimumWidth(self.LABEL_WIDTH)       # dates line up under each other
        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("ddd d MMM yyyy")
        self.date.setAccessibleName(f"{name}: date")
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setMinimumWidth(96)
        self.time.setAccessibleName(f"{name}: time")
        for w in (self.date, self.time):
            w.setKeyboardTracking(False)
        self.date.dateChanged.connect(self._changed)
        self.time.timeChanged.connect(self._changed)
        self.on.clicked.connect(self._toggled)
        self.setLayout(hbox(self.on, self.date, label("at"), self.time, None, spacing=8))

    def _changed(self, _=None):
        if self.on.isChecked():
            self.edited.emit()

    def _toggled(self, _=None):
        for w in (self.date, self.time):
            w.setEnabled(self.on.isChecked())
        self.edited.emit()

    def local(self) -> QDateTime:
        return QDateTime(self.date.date(), self.time.time())

    def value(self):
        if not self.on.isChecked():
            return None
        return self.local().toUTC().toString("yyyy-MM-ddTHH:mm:ssZ")

    def set_value(self, value):
        d = QDateTime.fromString(str(value or ""), Qt.ISODate) if value else QDateTime()
        if d.isValid():
            d = d.toLocalTime()
        else:
            d = QDateTime(QDate.currentDate().addDays(7), self.DEFAULT_TIME)
        for w in (self.date, self.time):
            w.blockSignals(True)
        self.date.setDate(d.date())
        self.time.setTime(d.time())
        for w in (self.date, self.time):
            w.blockSignals(False)
        on = bool(value) and QDateTime.fromString(str(value), Qt.ISODate).isValid()
        self.on.setChecked(on)
        for w in (self.date, self.time):
            w.setEnabled(on)


class WordLimitField(FieldWidget):
    """None (no limit) or {"min": int|None, "max": int|None}; 0 shows as "none"."""

    def __init__(self, name: str):
        super().__init__()
        self.on = QCheckBox("Limit the number of words")
        self.lo, self.hi = QSpinBox(), QSpinBox()
        for s, what in ((self.lo, "Minimum words"), (self.hi, "Maximum words")):
            s.setRange(0, 100000)
            s.setSpecialValueText("none")
            s.setAccessibleName(what)
            s.setKeyboardTracking(False)
            s.valueChanged.connect(lambda _: self.edited.emit())
        self.on.clicked.connect(self._toggled)
        self.setLayout(hbox(self.on, label("at least"), self.lo, label("at most"), self.hi,
                            None, spacing=8))

    def _toggled(self, _=None):
        for s in (self.lo, self.hi):
            s.setEnabled(self.on.isChecked())
        self.edited.emit()

    def value(self):
        if not self.on.isChecked():
            return None
        return {"min": self.lo.value() or None, "max": self.hi.value() or None}

    def set_value(self, value):
        for s, key in ((self.lo, "min"), (self.hi, "max")):
            s.blockSignals(True)
            s.setValue((value or {}).get(key) or 0)
            s.blockSignals(False)
            s.setEnabled(bool(value))
        self.on.setChecked(bool(value))


class ProblemLabel(QWidget):
    """The messages under a field: what to fix (✕) or note (ⓘ)."""

    def __init__(self):
        super().__init__()
        self.text = label("", "", wrap=True)
        self.text.setObjectName("fieldproblem")
        self.setLayout(hbox(self.text))
        self.setVisible(False)

    def show_problems(self, problems) -> None:
        lines = [("✕ " if p.blocking else "ⓘ ") + p.message for p in problems]
        self.text.setText("<br>".join(lines))
        restyle(self.text, kind="fix" if any(p.blocking for p in problems) else "note")
        self.setVisible(bool(lines))


def row_frame() -> QFrame:
    f = QFrame()
    f.setObjectName("student")
    return f

