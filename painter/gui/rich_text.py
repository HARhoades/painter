"""Question text: plain HTML in the draft, a rich-text editor in the window.

Qt's own HTML export is full of inline styles, so the editor's document is
written back as clean, small HTML instead (p, br, strong, em, u, sub, sup,
ul/ol/li, and img for images in the draft's media folder, with src, alt,
width and height). HTML that uses anything else (images already in Canvas,
tables, maths, links, styled spans from Canvas) can't be shown in the editor
without losing something, so the window edits it as source instead (see
is_simple_html).
"""
from __future__ import annotations

from html import escape
from html.parser import HTMLParser

from PySide6.QtGui import QFont, QTextCharFormat, QTextDocument, QTextFormat, QTextListFormat

from painter.quiz.media import is_local

SIMPLE_TAGS = {"p", "br", "strong", "b", "em", "i", "u", "sub", "sup", "ul", "ol", "li",
               "div", "span"}
# attributes a simple tag may carry and still be edited as rich text
HARMLESS_ATTRS = {"dir"}
IMG_ATTRS = {"src", "alt", "width", "height"}


class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.simple = True

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            ok = all(a in IMG_ATTRS for a, _ in attrs) and is_local(dict(attrs).get("src"))
        else:
            ok = tag in SIMPLE_TAGS and all(a in HARMLESS_ATTRS for a, _ in attrs)
        if not ok:
            self.simple = False

    handle_startendtag = handle_starttag


def is_simple_html(html: str) -> bool:
    """True if the rich-text editor can show this without losing anything."""
    scan = _Scan()
    scan.feed(html or "")
    scan.close()
    return scan.simple


def _wrap(text: str, fmt: QTextCharFormat) -> str:
    out = escape(text, quote=False).replace(" ", "<br>")
    va = fmt.verticalAlignment()
    if va == QTextCharFormat.AlignSubScript:
        out = f"<sub>{out}</sub>"
    elif va == QTextCharFormat.AlignSuperScript:
        out = f"<sup>{out}</sup>"
    if fmt.fontUnderline():
        out = f"<u>{out}</u>"
    if fmt.fontItalic():
        out = f"<em>{out}</em>"
    if fmt.fontWeight() >= QFont.DemiBold:
        out = f"<strong>{out}</strong>"
    return out


def image_html(fmt) -> str:
    """An image in the editor as <img src alt width height> (only what is set)."""
    im = fmt.toImageFormat()
    attrs = [("src", im.name()), ("alt", im.property(QTextFormat.ImageAltText) or "")]
    for key, value in (("width", im.width()), ("height", im.height())):
        if value and value > 0:
            attrs.append((key, f"{value:g}"))
    return "<img " + " ".join(f'{k}="{escape(str(v))}"' for k, v in attrs) + ">"


def _block_html(block) -> str:
    parts = []
    it = block.begin()
    while not it.atEnd():
        frag = it.fragment()
        if frag.isValid() and frag.charFormat().isImageFormat():
            parts.append(image_html(frag.charFormat()) * len(frag.text()))
        elif frag.isValid():
            parts.append(_wrap(frag.text(), frag.charFormat()))
        it += 1
    return "".join(parts)


def _list_tag(text_list) -> str:
    style = text_list.format().style()
    ordered = style in (QTextListFormat.ListDecimal, QTextListFormat.ListLowerAlpha,
                        QTextListFormat.ListUpperAlpha, QTextListFormat.ListLowerRoman,
                        QTextListFormat.ListUpperRoman)
    return "ol" if ordered else "ul"


def doc_to_html(doc: QTextDocument) -> str:
    """The editor's content as clean HTML; "" when there is no text."""
    if not doc.toPlainText().replace("\ufffc", "x").strip():
        return ""
    out, open_list = [], None
    block = doc.begin()
    while block.isValid():
        lst = block.textList()
        if open_list is not None and lst is not open_list[0]:
            out.append(f"</{open_list[1]}>")
            open_list = None
        inner = _block_html(block)
        if lst is not None:
            if open_list is None:
                open_list = (lst, _list_tag(lst))
                out.append(f"<{open_list[1]}>")
            out.append(f"<li>{inner}</li>")
        elif inner:
            out.append(f"<p>{inner}</p>")
        block = block.next()
    if open_list is not None:
        out.append(f"</{open_list[1]}>")
    return "".join(out)
