"""Images in a quiz's text (question text, choices, feedback, instructions...).

An image Painter added lives in the draft's media folder and is written into
the HTML as <img src="media/castle.png" alt="...">. A push uploads it to the
course's files and points the src at the uploaded copy. An image already in
Canvas (a pulled quiz) has a Canvas URL and is left as it is.

No I/O here: whether a media file exists is asked through a callable.
"""
from __future__ import annotations

from html.parser import HTMLParser

MEDIA_PREFIX = "media/"
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp")


class _Images(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[dict] = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.found.append(dict(attrs))

    handle_startendtag = handle_starttag


def images_in(html: str) -> list[dict]:
    """Each <img>'s attributes, in order."""
    if "<img" not in (html or ""):
        return []
    p = _Images()
    p.feed(html)
    p.close()
    return p.found


def is_local(src) -> bool:
    """An image kept in the draft's media folder (not yet in Canvas)."""
    return str(src or "").startswith(MEDIA_PREFIX)


def html_in(obj, where: str = ""):
    """(where, html) for every string in obj that holds an <img> (nested dicts
    and lists included): the question text, choices, feedback..."""
    if isinstance(obj, str):
        if "<img" in obj:
            yield where, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in ("canvas_extra", "canvas_item"):
                yield from html_in(v, k if not where else f"{where}.{k}")
    elif isinstance(obj, list):
        for v in obj:
            yield from html_in(v, where)


def field_of(where: str) -> str:
    """The card field a problem belongs under ("stem_html", "choices"...)."""
    head = where.split(".")[0]
    return {"body": where.split(".")[1] if "." in where else ""}.get(head, head)


def check_images(obj, problems, exists=None) -> list[str]:
    """Missing alt text (a heads-up: screen readers have nothing to read),
    media files that aren't there (when exists is given), and an src that is
    neither a media file nor a web address. Returns the local images used."""
    local: list[str] = []
    for where, html in html_in(obj):
        field = field_of(where)
        for img in images_in(html):
            src = (img.get("src") or "").strip()
            if not src:
                problems(field, "an image has no source")
                continue
            if not (img.get("alt") or "").strip() and img.get("role") != "presentation":
                problems(field, f"the image {src.rsplit('/', 1)[-1]} has no alt text "
                         "(what a screen reader says)", blocking=False)
            if is_local(src):
                local.append(src)
                if exists is not None and not exists(src):
                    problems(field, f"the image {src} isn't in the draft's media folder")
            elif not src.startswith(("http://", "https://", "/")):
                problems(field, f"the image {src} isn't in the draft's media folder or on "
                         "the web")
    return local
