"""The hot spot input: the image, the region's shape, and clicking to draw it.

Clicks are stored as proportions of the image (0 to 1), as Canvas wants them:
square = two opposite corners (stored top-left, bottom-right); oval = the
centre, then a corner of the box around it (stored as centre, width/height);
polygon = each corner in turn. Bound to the card's body and the draft's folder
(images are copied into the draft's media folder).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from painter.gui.quiz_fields import FieldWidget
from painter.gui.widgets import button, hbox, label
from painter.quiz.types.hot_spot import SHAPES
from painter.storage.quizlib import add_media

SHAPE_NAMES = {"square": "Rectangle", "oval": "Oval", "polygon": "Polygon"}
WIDTH = 520


def square_from(a: dict, b: dict) -> list[dict]:
    return [{"x": min(a["x"], b["x"]), "y": min(a["y"], b["y"])},
            {"x": max(a["x"], b["x"]), "y": max(a["y"], b["y"])}]


def oval_from(centre: dict, corner: dict) -> list[dict]:
    return [centre, {"x": round(2 * abs(corner["x"] - centre["x"]), 6),
                     "y": round(2 * abs(corner["y"] - centre["y"]), 6)}]


class RegionCanvas(QWidget):
    """The image with the region drawn over it; a click is clicked(x, y) in 0..1."""
    clicked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.pixmap: QPixmap | None = None
        self.shape, self.points, self.pending = "square", [], []
        self.setMinimumHeight(120)
        self.setAccessibleName("Image: click to draw the region")

    def set_image(self, pixmap: QPixmap | None) -> None:
        self.pixmap = pixmap if pixmap and not pixmap.isNull() else None
        h = 120 if self.pixmap is None else \
            int(WIDTH * self.pixmap.height() / max(self.pixmap.width(), 1))
        self.setFixedSize(WIDTH, max(h, 60))
        self.update()

    def mousePressEvent(self, e):                              # noqa: N802 (Qt name)
        if self.pixmap is not None and e.button() == Qt.LeftButton:
            p = e.position()
            self.clicked.emit(min(max(p.x() / self.width(), 0), 1),
                              min(max(p.y() / self.height(), 0), 1))

    def _xy(self, p: dict) -> QPointF:
        return QPointF(p["x"] * self.width(), p["y"] * self.height())

    def paintEvent(self, _):                                   # noqa: N802 (Qt name)
        g = QPainter(self)
        g.setRenderHint(QPainter.Antialiasing)
        if self.pixmap is None:
            g.drawText(self.rect(), Qt.AlignCenter, "Choose an image to draw on")
            return
        g.drawPixmap(self.rect(), self.pixmap)
        g.setPen(QPen(QColor("#B4233C"), 2))
        g.setBrush(QColor(180, 35, 60, 60))
        pts = self.points
        if self.shape == "square" and len(pts) == 2:
            g.drawRect(QRectF(self._xy(pts[0]), self._xy(pts[1])))
        elif self.shape == "oval" and len(pts) == 2:
            w, h = pts[1]["x"] * self.width(), pts[1]["y"] * self.height()
            c = self._xy(pts[0])
            g.drawEllipse(QRectF(c.x() - w / 2, c.y() - h / 2, w, h))
        elif self.shape == "polygon" and len(pts) >= 2:
            g.drawPolygon(QPolygonF([self._xy(p) for p in pts]))
        for p in self.pending or (pts if self.shape == "polygon" else []):
            g.drawEllipse(self._xy(p), 3, 3)


class HotSpotField(FieldWidget):
    def __init__(self, name: str):
        super().__init__()
        self.body: dict = {}
        self.folder: Path | None = None
        self.canvas = RegionCanvas()
        self.canvas.clicked.connect(self._click)
        self.shapes = {s: button(SHAPE_NAMES[s], "chip", lambda _=False, k=s: self._shape(k))
                       for s in SHAPES}
        for b in self.shapes.values():
            b.setCheckable(True)
        self.note = label("", "muted", wrap=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(hbox(button("Choose image…", "secondary", self.choose), None,
                           *self.shapes.values(),
                           button("Clear", "secondary", self._clear), spacing=6))
        lay.addWidget(self.canvas)
        lay.addWidget(self.note)

    def bind(self, body: dict, folder: Path | None = None) -> None:
        self.body = body
        self.folder = folder if folder is not None else self.folder
        self.refresh()

    def choose(self) -> None:
        start = str(self.folder or Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Choose the image", start,
                                              "Images (*.png *.jpg *.jpeg *.gif *.webp)")
        if path:
            self.use_image(Path(path))

    def use_image(self, path: Path) -> None:
        """Copy the image into the draft's media folder and use it."""
        if self.folder is None:
            self.note.setText("Save the quiz first: images are kept in its folder.")
            return
        self.body["image_file"] = add_media(self.folder, path)
        self.body["image_url"] = None
        self.body["points"] = []
        self.refresh()
        self.edited.emit()

    def _shape(self, shape: str) -> None:
        if shape != self.body.get("shape"):
            self.body["shape"], self.body["points"] = shape, []
            self.canvas.pending = []
        self.refresh()
        self.edited.emit()

    def _clear(self) -> None:
        self.body["points"], self.canvas.pending = [], []
        self.refresh()
        self.edited.emit()

    def _click(self, x: float, y: float) -> None:
        p, shape = {"x": round(x, 6), "y": round(y, 6)}, self.body.get("shape") or "square"
        if shape == "polygon":
            self.body["points"] = list(self.body.get("points") or []) + [p]
        else:
            pending = self.canvas.pending + [p]
            if len(pending) == 2:
                make = square_from if shape == "square" else oval_from
                self.body["points"], pending = make(*pending), []
            else:
                self.body["points"] = []
            self.canvas.pending = pending
        self.refresh()
        self.edited.emit()

    def refresh(self) -> None:
        b = self.body
        for s, btn in self.shapes.items():
            btn.setChecked(s == (b.get("shape") or "square"))
        image = (self.folder / b["image_file"]) if self.folder and b.get("image_file") else None
        self.canvas.set_image(QPixmap(str(image)) if image and image.exists() else None)
        self.canvas.shape, self.canvas.points = b.get("shape") or "square", b.get("points") or []
        hint = {"square": "Click two opposite corners.",
                "oval": "Click the centre, then a corner of the box around the oval.",
                "polygon": "Click each corner in turn."}[self.canvas.shape]
        where = ("The image is in Canvas; choose a copy of it to draw on." if
                 b.get("image_url") and not image else "")
        self.note.setText(" ".join(x for x in (where, hint) if x))

    def value(self):
        return self.body.get("points") or []

    def set_value(self, value):
        pass                                    # drawn from the bound body
