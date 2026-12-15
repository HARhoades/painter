"""Rubric grading G5: a student's downloaded files, for the Grade screen's
submissions pane. Reads only what Download submissions wrote; never asks Canvas.

Layouts written by a download (services/submissions.py):
    <root>/<Assignment>_<aid>/<Last-First>_<cid>/file              (default)
    <root>/<Assignment>_<aid>/<section>/<Last-First>_<cid>/file    (a folder per section)
    <root>/<Assignment>_<aid>/[<section>/]<Last-First>_<cid>__file (flat)
An archive is unpacked beside itself into a folder named after it (its stem).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import fnmatch
from pathlib import Path, PurePosixPath
import re
import tempfile
import zipfile

from painter.config import default_download_root
from painter.storage.atomic import PART_SUFFIX
from painter.storage.files import IS_WINDOWS, mark_from_internet, mark_tree

HIDDEN_NAMES = {"thumbs.db", "desktop.ini", "__macosx", ".ds_store"}
HIDDEN_SUFFIXES = {PART_SUFFIX}              # a download still in progress
MAX_ZIP_ENTRIES = 2000

# ---- what a file is, and what may open it ---------------------------------------------
PDF = {".pdf"}
IMAGE = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac", ".wma"}
VIDEO = {".mp4", ".m4v", ".mov", ".avi", ".wmv", ".webm", ".mkv", ".mpeg", ".mpg"}
TABLE = {".csv", ".tsv"}
TEXT = {".txt", ".md", ".log", ".json", ".xml", ".yaml", ".yml", ".ini", ".cfg", ".toml",
        ".html", ".htm", ".css", ".js", ".ts", ".jsx", ".tsx", ".py", ".ipynb", ".java", ".c",
        ".h", ".cpp", ".hpp", ".cs", ".go", ".rs", ".rb", ".php", ".sql", ".sh", ".ps1", ".bat",
        ".cmd", ".vbs", ".r", ".m", ".swift", ".kt", ".svg", ".tex", ".bib", ".rst"}
OFFICE = {".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".odt",
          ".xls", ".xlsx", ".xlsm", ".xlsb", ".xlt", ".xltx", ".ods",
          ".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".odp"}
ARCHIVE = {".zip"}
# Only these go to another program: Office (opened in Protected View because of the
# internet mark), and PDF and media as a fallback when the pane can't show them.
OPEN_EXTERNALLY = OFFICE | PDF | AUDIO | VIDEO | IMAGE


def kind_of(path: Path | str) -> str:
    """pdf, image, audio, video, table, text, office, zip or other."""
    ext = PurePosixPath(str(path)).suffix.lower()
    for kind, exts in (("pdf", PDF), ("image", IMAGE), ("audio", AUDIO), ("video", VIDEO),
                       ("table", TABLE), ("text", TEXT), ("office", OFFICE), ("zip", ARCHIVE)):
        if ext in exts:
            return kind
    return "other"


# ---- which file opens first (G9) ------------------------------------------------------
WORD = {".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".odt"}
EXCEL = {".xls", ".xlsx", ".xlsm", ".xlsb", ".xlt", ".xltx", ".ods"}
POWERPOINT = {".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".odp"}
RULE_KINDS = {                                 # kind -> how a rule names it
    "pdf": "PDF files", "video": "Videos", "audio": "Audio", "image": "Images",
    "word": "Word documents", "excel": "Excel workbooks", "powerpoint": "PowerPoint files",
    "text": "Text and code", "table": "CSV and TSV tables",
}


def rule_kind_of(name: str) -> str:
    """kind_of, with Office split into word, excel and powerpoint."""
    ext = PurePosixPath(name).suffix.lower()
    for kind, exts in (("word", WORD), ("excel", EXCEL), ("powerpoint", POWERPOINT)):
        if ext in exts:
            return kind
    return kind_of(name)


@dataclass(frozen=True)
class OpenRule:
    """Open first a file of this kind, named like this pattern (a glob on the file
    name, any capitals), or both. A rule with neither matches nothing."""
    kind: str | None = None
    pattern: str | None = None

    def matches(self, name: str) -> bool:
        if not (self.kind or self.pattern):
            return False
        if self.kind and rule_kind_of(name) != self.kind:
            return False
        return not self.pattern or fnmatch.fnmatchcase(name.lower(), self.pattern.lower())

    def describe(self) -> str:
        kind = RULE_KINDS.get(self.kind or "", "Files")
        return f"{kind} named like {self.pattern}" if self.pattern else kind

    def to_data(self) -> dict:
        return {k: v for k, v in (("kind", self.kind), ("pattern", self.pattern)) if v}

    @classmethod
    def from_data(cls, data) -> "OpenRule | None":
        if not isinstance(data, dict):
            return None
        kind = data.get("kind") if data.get("kind") in RULE_KINDS else None
        pattern = str(data.get("pattern") or "").strip() or None
        return cls(kind, pattern) if kind or pattern else None


def rules_from(data) -> list[OpenRule]:
    """Rules from Settings; anything unreadable is skipped."""
    rules = [OpenRule.from_data(d) for d in (data if isinstance(data, list) else [])]
    return [r for r in rules if r is not None]


def _openable(nodes: list["Node"], depth: int = 0):
    """(node, depth) for every file the pane can open: not folders, not an archive
    that wasn't unpacked (its members are listed under it)."""
    for n in nodes:
        if n.is_dir or (n.kind == "zip" and n.member is None):
            yield from _openable(n.children, depth + 1)
        else:
            yield n, depth


def pick_first(nodes: list["Node"],
               rules: list[OpenRule]) -> tuple["Node | None", "OpenRule | None"]:
    """The file to open first and the rule that chose it, or (None, None) when no rule
    matches. Rules are tried in order; among the files one rule matches, the one
    nearest the student's folder, then the largest, then by name."""
    files = list(_openable(nodes))
    for rule in rules:
        hits = [(n, d) for n, d in files if rule.matches(n.name)]
        if hits:
            best = min(hits, key=lambda h: (h[1], -(h[0].size or 0), h[0].name.casefold()))
            return best[0], rule
    return None, None


_WORD = re.compile(r"[A-Za-z]{3,}")


def suggest_pattern(name: str, student: str = "") -> str | None:
    """A name pattern from one student's file that should match the others':
    'Roe-Rick_502_Final Report.pdf' (student 'Roe, Rick') -> '*report*'. The
    student's name, numbers and the extension are left out; the last word left
    is used, as in "Final Report" or "Lab4 Notebook"."""
    stem = PurePosixPath(name).stem
    own = {w.casefold() for w in re.findall(r"[A-Za-z]+", student)}
    words = [w for w in _WORD.findall(stem) if w.casefold() not in own]
    return f"*{words[-1].casefold()}*" if words else None


def may_open_externally(path: Path | str) -> bool:
    """Only an allowlisted type, judged by its last suffix: report.docx.exe is an .exe."""
    return PurePosixPath(str(path)).suffix.lower() in OPEN_EXTERNALLY


def hidden(name: str) -> bool:
    low = name.lower()
    return (low.startswith((".", "~$")) or low in HIDDEN_NAMES
            or PurePosixPath(low).suffix in HIDDEN_SUFFIXES or low.endswith(":zone.identifier"))


# ---- the student's files --------------------------------------------------------------
@dataclass
class Node:
    name: str
    path: Path                               # on disk; for a zip member, the zip itself
    is_dir: bool = False
    member: str | None = None                # inside an unextracted zip
    size: int | None = None
    children: list["Node"] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return "folder" if self.is_dir else kind_of(self.member or self.path)


@dataclass
class StudentFiles:
    nodes: list[Node]                        # what to list, folders first
    folders: list[Path]                      # the student's own folders, to open


@dataclass
class SubmissionIndex:
    root: Path
    assignment_dirs: list[Path]
    students: dict[int, StudentFiles] = field(default_factory=dict)
    matched: bool = True                     # found by assignment id, not taken as given

    def for_student(self, canvas_id: int | None) -> StudentFiles:
        return self.students.get(canvas_id, StudentFiles([], []))


_STUDENT_DIR = re.compile(r"_(\d+)$")
_FLAT_FILE = re.compile(r"_(\d+)__(.+)$")


def assignment_dirs(root: Path, assignment_id: int) -> list[Path]:
    """<Name>_<aid> folders in root, or root itself if it is one."""
    suffix = f"_{assignment_id}"
    if not root.is_dir():
        return []
    if root.name.endswith(suffix):
        return [root]
    return sorted(d for d in root.iterdir() if d.is_dir() and d.name.endswith(suffix))


def find_root(candidates: list[str | Path], assignment_id: int) -> Path | None:
    """The first candidate holding this assignment's folder; then the course folders
    under the default download folder."""
    tried = [Path(c) for c in candidates if c]
    base = default_download_root()
    if base.is_dir():
        tried += sorted(d for d in base.iterdir() if d.is_dir())
    return next((p for p in tried if assignment_dirs(p, assignment_id)), None)


def holds_submissions(folder: Path) -> bool:
    """Student folders or flat student files in folder, or one level down (sections)."""
    if not folder.is_dir():
        return False
    for entry in folder.iterdir():
        if _is_student_entry(entry):
            return True
        if entry.is_dir() and not hidden(entry.name) and not _STUDENT_DIR.search(entry.name):
            if any(_is_student_entry(e) for e in entry.iterdir()):
                return True
    return False


def _is_student_entry(entry: Path) -> bool:
    """A flat student file, or a student's folder (one with no students inside:
    an assignment folder is named <Name>_<id> too)."""
    if _FLAT_FILE.search(entry.name):
        return True
    return (entry.is_dir() and bool(_STUDENT_DIR.search(entry.name))
            and not _has_students(entry, 2))


def _has_students(folder: Path, depth: int) -> bool:
    for e in folder.iterdir():
        if _FLAT_FILE.search(e.name) or (e.is_dir() and _STUDENT_DIR.search(e.name)
                                         and not any(True for _ in _subdirs_named(e))):
            return True
        if depth > 1 and e.is_dir() and not _STUDENT_DIR.search(e.name) \
                and _has_students(e, depth - 1):
            return True
    return False


def _subdirs_named(folder: Path):
    """Sub-folders named like a student's: a folder holding them is not a student."""
    return (d for d in folder.iterdir() if d.is_dir() and _STUDENT_DIR.search(d.name))


def other_assignments(root: Path | None) -> list[tuple[str, Path]]:
    """Downloaded assignment folders in root, as (name, folder): for grading one
    assignment from another's submissions (a separate grading assignment)."""
    if root is None or not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        m = _STUDENT_DIR.search(d.name)
        if d.is_dir() and m and holds_submissions(d):
            name = d.name[:m.start()].replace("---", " – ").replace("-", " ").strip()
            out.append((f"{name} ({m.group(1)})", d))
    return out


def index_submissions(root: Path, assignment_id: int) -> SubmissionIndex:
    """Every student's files for the assignment, by Canvas id, in one pass.
    A folder with no folder for this assignment but students in it (an assignment,
    section or student folder the user chose) is taken as it is."""
    dirs, matched = assignment_dirs(root, assignment_id), True
    if not dirs and root.is_dir():
        matched = False
        if _STUDENT_DIR.search(root.name) and not holds_submissions(root):
            dirs = [root.parent]                 # a student's own folder: their section
        elif holds_submissions(root):
            dirs = [root]
    index = SubmissionIndex(root, dirs, matched=matched)
    for adir in index.assignment_dirs:
        sections = [d for d in adir.iterdir() if d.is_dir() and not hidden(d.name)
                    and not _STUDENT_DIR.search(d.name) and not _FLAT_FILE.search(d.name)]
        for place in [adir] + sections:
            _index_place(index, place)
    for files in index.students.values():
        files.nodes.sort(key=lambda n: (not n.is_dir, n.name.lower()))
    return index


def _index_place(index: SubmissionIndex, place: Path) -> None:
    """A folder holding student folders or flat files (an assignment or section folder)."""
    entries = sorted(place.iterdir())
    names = {e.name for e in entries}
    for entry in entries:
        if hidden(entry.name):
            continue
        flat = _FLAT_FILE.search(entry.name)
        folder = _STUDENT_DIR.search(entry.name) if entry.is_dir() else None
        if folder and not flat:
            files = index.students.setdefault(int(folder.group(1)), StudentFiles([], []))
            files.folders.append(entry)
            files.nodes += tree(entry)
        elif flat:
            files = index.students.setdefault(int(flat.group(1)), StudentFiles([], []))
            if entry.is_dir():
                files.nodes.append(Node(flat.group(2), entry, True, children=tree(entry)))
            elif not _extracted(entry, names):
                files.nodes.append(_file_node(entry, flat.group(2)))
            if place not in files.folders:
                files.folders.append(place)


def _extracted(path: Path, names: set[str]) -> bool:
    """An archive the download already unpacked beside itself: list the folder only."""
    return kind_of(path) == "zip" and path.stem in names


def tree(folder: Path) -> list[Node]:
    out = []
    entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    names = {e.name for e in entries}
    for entry in entries:
        if hidden(entry.name):
            continue
        if entry.is_dir():
            out.append(Node(entry.name, entry, True, children=tree(entry)))
        elif not _extracted(entry, names):
            out.append(_file_node(entry, entry.name))
    return out


def _file_node(path: Path, name: str) -> Node:
    node = Node(name, path, size=path.stat().st_size)
    if kind_of(path) == "zip":
        node.children = zip_nodes(path)
    return node


def zip_nodes(path: Path) -> list[Node]:
    """An archive that wasn't unpacked: its files, flat, by their path inside."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()][:MAX_ZIP_ENTRIES]
    except (OSError, zipfile.BadZipFile):
        return []
    return [Node(i.filename, path, member=i.filename, size=i.file_size) for i in infos
            if not any(hidden(part) for part in PurePosixPath(i.filename).parts)]


def extract_member(zip_path: Path, member: str, host_url: str = "") -> Path:
    """One file from an archive into a new temporary folder, marked as downloaded.
    Refuses a member that would land outside that folder."""
    dest = Path(tempfile.mkdtemp(prefix="painter-zip-"))
    target = (dest / member).resolve()
    if not target.is_relative_to(dest.resolve()):
        raise ValueError(f"{member} is not a safe path inside {zip_path.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf, zf.open(member) as src, open(target, "wb") as out:
        while chunk := src.read(1 << 20):
            out.write(chunk)
    mark_from_internet(target, host_url)
    return target


# ---- marking files downloaded before G5 ------------------------------------------------
@dataclass
class MarkResult:
    marked: int
    problems: list[str]
    supported: bool = IS_WINDOWS


def mark_earlier_downloads(root: Path, host_url: str = "") -> MarkResult:
    """Give every file under root the internet mark (Windows; a no-op elsewhere)."""
    marked, problems = mark_tree(root, host_url)
    return MarkResult(marked, problems, IS_WINDOWS)
