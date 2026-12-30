"""A Canvas page's HTML as plain text a person or a model can read."""
from __future__ import annotations

from html.parser import HTMLParser
import re

BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "tr", "section",
          "blockquote", "pre", "hr", "dl", "dt", "dd", "figure", "header", "footer", "article"}
SILENT = {"script", "style", "template", "noscript"}


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.lists: list[int | None] = []      # the next number, or None for bullets
        self.silent, self.pre = 0, 0
        self.link = ""
        self.links: list[tuple[str, str]] = []     # (words, address)
        self.words: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in SILENT:
            self.silent += 1
        elif tag in ("ul", "ol"):
            self.lists.append(1 if tag == "ol" else None)
        elif tag == "li":
            n = self.lists[-1] if self.lists else None
            self.out.append("\n" + "  " * max(len(self.lists) - 1, 0)
                            + ("- " if n is None else f"{n}. "))
            if n is not None:
                self.lists[-1] = n + 1
        elif tag == "br":
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag == "img" and not self.silent:
            self.out.append(f"[Picture: {a.get('alt') or 'no description'}]")
        elif tag == "a" and a.get("href"):
            self.link, self.words = a["href"], []
        self._gap(tag, True)
        if tag == "pre":
            self.pre += 1

    def _gap(self, tag: str, opening: bool) -> None:
        """The blank line around a block. A table's rows and a list's items keep
        together, and a list inside a list belongs to its item."""
        inner = len(self.lists) > (1 if opening else 0)
        if tag == "tr" and opening:
            self.out.append("\n")
        elif tag in ("ul", "ol") and not inner or tag in BLOCKS - {"tr", "ul", "ol"}:
            self.out.append("\n\n")

    def handle_endtag(self, tag):
        if tag in SILENT:
            self.silent = max(self.silent - 1, 0)
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        elif tag == "a" and self.link:
            words = " ".join("".join(self.words).split())
            if words != self.link:
                self.out.append(f" ({self.link})")
            self.links.append((words, self.link))
            self.link = ""
        self._gap(tag, False)
        if tag == "pre":
            self.pre = max(self.pre - 1, 0)

    def handle_data(self, data):
        if self.silent:
            return
        text = data if self.pre else re.sub(r"\s+", " ", data)
        self.out.append(text)
        if self.link:
            self.words.append(text)


def html_to_text(html: str) -> tuple[str, list[tuple[str, str]]]:
    """(the text, its links as (words, address)). Lists, tables and line breaks are
    kept; scripts and styles aren't text."""
    p = _Text()
    p.feed(html or "")
    p.close()
    lines = [re.sub(r"(?<=\S)[ \t]+$", "", ln) for ln in "".join(p.out).split("\n")]
    lines = [re.sub(r"^ (?! )", "", ln) if not ln.startswith(" | ") else ln[3:] for ln in lines]
    return re.sub(r"\n(\s*\n){2,}", "\n\n", "\n".join(lines)).strip(), p.links
