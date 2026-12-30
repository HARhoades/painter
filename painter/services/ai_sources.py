"""Files for a model: reading them as text, and noticing student information.

Text, Word, Excel and PowerPoint files become text, which every model can take and
which "See what will be sent" can show exactly. Pictures stay pictures. A PDF gives
its text and itself. What can't be read is refused with the reason, never added
empty.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Callable
import xml.etree.ElementTree as ET
import zipfile

from painter.domain.roster import STUDENT_COLUMNS
from painter.errors import InvalidInput, MissingDependency
from painter.llm import model as m
from painter.llm.conversation import Attachment, new_id
from painter.services.grade_files import GradeFileError, parse_grade_file
from painter.storage.tabular import read_records

TEXT_MOST = 5 * 1024 * 1024            # bytes of a text file
FILE_MOST = 25 * 1024 * 1024           # bytes of any file
UNPACKED_MOST = 100 * 1024 * 1024      # bytes of one part of an Office file, unpacked
IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".gif": "image/gif", ".webp": "image/webp"}
OLD_OFFICE = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
GRADES = "it's a grade file"
CLASS_LIST = "it lists students"
STUDENT_FOLDER = "it's from a folder of students' work or grades"

PdfText = Callable[[Path], str]


def stamp_of(path: Path) -> str:
    st = Path(path).stat()
    return f"{st.st_mtime_ns}:{st.st_size}"


def changed(f: Attachment) -> bool:
    """The file on disk isn't what was added (a file that's gone isn't a change)."""
    try:
        return bool(f.source) and stamp_of(Path(f.source)) != f.stamp
    except OSError:
        return False


def read_file(path: Path, pdf_text: PdfText | None = None,
              student_folders=()) -> tuple[Attachment, str]:
    """(the file, why it holds student information or ""). InvalidInput says why a
    file can't be used. pdf_text: reads a PDF's text (the window has a reader)."""
    path = Path(path)
    if not path.is_file():
        raise InvalidInput(f"{path.name} isn't a file that can be read.")
    if path.stat().st_size > FILE_MOST:
        raise InvalidInput(f"{path.name} is larger than {FILE_MOST // 2**20} MB.")
    f = Attachment(new_id(), path.name, m.FILE_TEXT, source=str(path), stamp=stamp_of(path))
    kind = path.suffix.lower()
    if kind in OLD_OFFICE:
        raise InvalidInput(f"{path.name} is in an old Office format. Save it as "
                           f"{OLD_OFFICE[kind]} and add that.")
    if kind in IMAGES:
        f.kind, f.media_type, f.data = m.IMAGE, IMAGES[kind], path.read_bytes()
    elif kind == ".pdf":
        f.kind, f.media_type, f.data = m.PDF, "application/pdf", path.read_bytes()
        f.text = (pdf_text(path) if pdf_text else "").strip()
    elif kind in (".docx", ".docm", ".pptx", ".pptm"):
        f.text = _office_text(path, kind)
    elif kind in (".xlsx", ".xlsm"):
        f.text = _workbook_text(path)
    else:
        f.text = _plain_text(path)
    if not f.text.strip() and not f.data:
        raise InvalidInput(f"{path.name} has no text to send.")
    why = student_why(path, student_folders)
    f.student_info = bool(why)
    return f, why


def _plain_text(path: Path) -> str:
    if path.stat().st_size > TEXT_MOST:
        raise InvalidInput(f"{path.name} is larger than {TEXT_MOST // 2**20} MB, which is more "
                           "than any model can take in.")
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    if b"\x00" in raw:
        raise InvalidInput(f"{path.name} isn't a kind of file Painter can read as text.")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


# ---- Office files ------------------------------------------------------------------------
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    if z.getinfo(name).file_size > UNPACKED_MOST:
        raise InvalidInput("The file unpacks to far more than a document would.")
    return ET.fromstring(z.read(name))


def _office_text(path: Path, kind: str) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            if kind.startswith(".doc"):
                return _word(_xml(z, "word/document.xml").find(f"{_W}body"))
            slides = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.findall(r"\d+", n)[-1]))
            return "\n\n".join(f"Slide {i}\n" + "\n".join(
                "".join(t.text or "" for t in p.iter(f"{_A}t")) for p in _xml(z, n).iter(f"{_A}p"))
                for i, n in enumerate(slides, 1))
    except InvalidInput:
        raise
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError, AttributeError,
            NotImplementedError):
        raise InvalidInput(f"{path.name} can't be read. It may be damaged or have a "
                           "password.") from None


def _paragraph(p) -> str:
    out = []
    for e in p.iter():
        if e.tag == f"{_W}t":
            out.append(e.text or "")
        elif e.tag == f"{_W}tab":
            out.append("\t")
        elif e.tag in (f"{_W}br", f"{_W}cr"):
            out.append("\n")
    return "".join(out)


def _word(body) -> str:
    """Paragraphs in order, and tables a row to a line. Deleted text (tracked
    changes) is w:delText, so it isn't included."""
    out = []
    for e in body:
        if e.tag == f"{_W}p":
            out.append(_paragraph(e))
        elif e.tag == f"{_W}tbl":
            out += [" | ".join(" ".join(_paragraph(p) for p in cell.iter(f"{_W}p"))
                               for cell in row.findall(f"{_W}tc")) for row in e.iter(f"{_W}tr")]
        elif e.tag == f"{_W}sdt":
            out += [_paragraph(p) for p in e.iter(f"{_W}p")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _workbook_text(path: Path) -> str:
    try:
        import openpyxl
    except ImportError:
        raise MissingDependency("Reading Excel files needs openpyxl (pip install openpyxl). "
                                "Or save the sheet as CSV and add that.") from None
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out = []
        for sheet in book.worksheets:
            rows = [["" if v is None else str(v) for v in row]
                    for row in sheet.iter_rows(values_only=True)]
            rows = [r for r in rows if any(r)]
            if rows:
                wide = max(i + 1 for r in rows for i, v in enumerate(r) if v)
                out.append(f"Sheet: {sheet.title}\n" + "\n".join("\t".join(r[:wide])
                                                                for r in rows))
        book.close()
    except Exception:                          # noqa: BLE001 - openpyxl raises many kinds
        raise InvalidInput(f"{path.name} can't be read. It may be damaged or have a "
                           "password.") from None
    return "\n\n".join(out)


# ---- student information -----------------------------------------------------------------
def student_why(path: Path, folders=()) -> str:
    """Why this file certainly holds student information, or "". It isn't guessed at:
    "" only means Painter doesn't know."""
    for folder in folders:
        try:
            Path(path).resolve().relative_to(Path(folder).resolve())
            return STUDENT_FOLDER
        except (ValueError, OSError):
            continue
    suffix = Path(path).suffix.lower()
    if suffix == ".txt":
        try:
            if parse_grade_file(path).students:
                return GRADES
        except (GradeFileError, OSError, ValueError):
            pass
    if suffix == ".csv":
        try:
            columns, _ = read_records(path)
            if STUDENT_COLUMNS & {str(c).strip() for c in columns}:
                return CLASS_LIST
        except Exception:                      # noqa: BLE001 - not a table: not a class list
            pass
    return ""
