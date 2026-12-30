"""Settings shared by every front end."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date
import json
import os
from pathlib import Path
import sys


TOKEN_ENV = "CANVAS_API_TOKEN"


# Files a download fetches at once: the window's Settings and the CLI's
# --jobs share this default and range (phase 7).
DEFAULT_WORKERS = 4
MAX_WORKERS = 8


def clamp_workers(value) -> int:
    """A worker count from a settings file: 1..MAX_WORKERS, else the default."""
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_WORKERS
    return value if 1 <= value <= MAX_WORKERS else DEFAULT_WORKERS


# Requests to Canvas in the air at once, over everything the window is doing
# (one token has one rate limit). Not the same as the files above: those come
# from the file store, and don't count against it.
DEFAULT_REQUESTS = 8
MAX_REQUESTS = 12


def clamp_requests(value) -> int:
    """Requests at once from a settings file: 1..MAX_REQUESTS, else the default."""
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_REQUESTS
    return value if 1 <= value <= MAX_REQUESTS else DEFAULT_REQUESTS


LEGACY_BROWSER_PROFILE = "canvas-browser-profile"   # old default, relative to cwd


def app_data_dir(env=None, platform: str | None = None) -> Path:
    """Per-user local (not roaming, not synced) folder for Painter's own data.

    The tool itself lives under OneDrive on some machines, so anything that
    holds a signed-in session must not default to a folder next to it
    (review finding 8).
    """
    env = os.environ if env is None else env
    platform = platform or sys.platform
    home = Path(env.get("USERPROFILE") or env.get("HOME") or Path.home())
    if platform.startswith("win"):
        base = Path(env["LOCALAPPDATA"]) if env.get("LOCALAPPDATA") \
            else home / "AppData" / "Local"
    elif platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(env["XDG_STATE_HOME"]) if env.get("XDG_STATE_HOME") \
            else home / ".local" / "state"
    return base / "painter"


# Folders (relative to the checkout) that .gitignore keeps out of git. Student
# work and local caches live only in these; tests keep this list and
# .gitignore in step.
IGNORED_DIRS = ("submissions", ".painter-cache", "grade-files")


def project_root() -> Path | None:
    """The source checkout Painter runs from (where .gitignore lives), or None
    when it is installed somewhere else."""
    root = Path(__file__).resolve().parent.parent
    return root if (root / "pyproject.toml").exists() and (root / ".gitignore").exists() else None


def default_download_root() -> Path:
    """Where downloads go unless the user picks a folder: inside the checkout's
    ignored submissions/ folder, so student work can't be committed by accident."""
    root = project_root()
    return root / IGNORED_DIRS[0] if root else Path.home() / "Documents" / "Painter"


def default_grades_root() -> Path:
    """Where the window keeps grade files: the checkout's ignored grade-files/
    folder (filled-in files hold grades and names, so they are never committed),
    else Documents/Painter/grade-files."""
    root = project_root()
    return root / IGNORED_DIRS[2] if root else Path.home() / "Documents" / "Painter" / "grade-files"


def cache_root() -> Path:
    """Where the local cache lives: the checkout's ignored .painter-cache/, or a
    cache folder in the per-user app data when Painter is installed elsewhere."""
    root = project_root()
    return root / IGNORED_DIRS[1] if root else app_data_dir() / "cache"


def exposed_in_repo(path) -> bool:
    """True when `path` is inside the checkout but outside every ignored folder,
    so files saved there could be committed."""
    root = project_root()
    if root is None or not str(path).strip():
        return False
    try:
        rel = Path(path).expanduser().resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return not rel.parts or rel.parts[0] not in IGNORED_DIRS


def in_source_folder(path) -> bool:
    """True when `path` is inside Painter's own folder (the checkout, or the
    installed package): no place for the user's quizzes and rubrics, which an
    update, a clean or a reinstall could remove."""
    if not str(path).strip():
        return False
    root = project_root() or Path(__file__).resolve().parent
    try:
        Path(path).expanduser().resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def default_browser_profile(env=None, platform: str | None = None) -> Path:
    """Where the signed-in browser profile for `painter quiz uploads` lives."""
    return app_data_dir(env, platform) / "browser-profile"


# ---- settings for the window ---------------------------------------------

SETTINGS_FILE = "settings.json"


# The Grade screen: four columns side by side; students, rubric and score in a row
# with the submissions full width underneath (for narrower screens); or a grid,
# students and rubric in a row with the submissions and score underneath.
GRADE_LAYOUTS = ("columns", "stacked", "grid")
MEDIA_RATES = (1.0, 1.25, 1.5, 2.0)          # playback speeds (gui/file_viewers.RATES)

@dataclass
class Settings:
    """What the window remembers between runs. Never holds the token."""
    base_url: str = ""
    course_id: int | None = None
    download_folder: str = ""
    grades_folder: str = ""
    credential_id: str = ""                         # saved-token id last used, or "env"
    options: dict = field(default_factory=dict)     # download option defaults
    course_terms: dict = field(default_factory=dict)  # course id -> {"ay", "term"} typed in
    course_folders: dict = field(default_factory=dict)  # course id -> grade-files folder chosen
    grade_naming: dict = field(default_factory=dict)    # defaults: {"prefix", "term"}
    course_naming: dict = field(default_factory=dict)   # course id -> {"prefix", "term",
                                                        #   "bases": {assignment id: base}}
    confirm_save: bool = True                       # ask before saving edits to grade files
    download_workers: int = DEFAULT_WORKERS         # files a download fetches at once
    canvas_requests: int = DEFAULT_REQUESTS         # requests to Canvas at once, all tasks
    quiz_library: str = ""                          # the folder the user chose for drafts
    rubric_library: str = ""                        # the folder the user chose for rubrics
    shared_chats: list = field(default_factory=list)  # assignments ("course:assignment") whose
                                                      #   sections share one model conversation
    prompt_folder: str = ""                         # the folder the user chose for prompts
    rubric_choices: dict = field(default_factory=dict)  # assignment id -> rubric file last used
    last_grading: dict = field(default_factory=dict)    # {"grade_file", "rubric"} graded last
    grade_summary_open: bool = True                     # the Grade screen's summary strip
    grade_files_open: bool = True                       # the Grade screen's submissions pane
    grade_layout: str = "columns"                       # "columns", "stacked" or "grid" (GRADE_LAYOUTS)
    sidebar_collapsed: bool = False                     # the task pane folded to icons
    media_rate: float = 1.0                             # playback speed of recordings (RATES)
    open_first: dict = field(default_factory=dict)      # assignment id -> [{"kind", "pattern"}]
    open_first_default: list = field(default_factory=list)  # tried after the assignment's
    late_policies: dict = field(default_factory=dict)   # course id -> {"default", "assignments"}
    window_geometry: str = ""                           # the main window's, when last closed
    submission_roots: dict = field(default_factory=dict)  # course id -> folder downloaded to
    submission_folders: dict = field(default_factory=dict)  # assignment id -> folder graded from
    model_connections: list = field(default_factory=list)  # llm/connections.py; never a key
    last_models: dict = field(default_factory=dict)     # pane -> the model last used in it
    extra: dict = field(default_factory=dict)       # keys this version doesn't know


def settings_path(env=None, platform: str | None = None) -> Path:
    return app_data_dir(env, platform) / SETTINGS_FILE


def load_settings(path: Path | None = None) -> Settings:
    """Missing or unreadable file: defaults. Unknown keys are kept in .extra."""
    return read_settings(path)[0]


def read_settings(path: Path | None = None) -> tuple[Settings, str]:
    """(settings, what's wrong with the file). A file that is there but can't be
    read gives defaults and the reason, so the caller doesn't write over it."""
    path = Path(path) if path else settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings(), ""
    except OSError as exc:
        return Settings(), f"it couldn't be opened ({exc.strerror or exc})"
    except (ValueError, RecursionError):
        return Settings(), "its contents are damaged"
    if not isinstance(data, dict):
        return Settings(), "its contents are damaged"
    return _checked(data), ""


def set_damaged_aside(path: Path | None = None) -> Path | None:
    """Rename a damaged settings file to settings.damaged-<date>.json, never over
    an earlier one. None if there's no file. OSError if it can't be renamed."""
    path = Path(path) if path else settings_path()
    if not path.exists():
        return None
    base, n = f"{path.stem}.damaged-{date.today():%Y-%m-%d}", 1
    aside = path.with_name(f"{base}{path.suffix}")
    while aside.exists():
        n += 1
        aside = path.with_name(f"{base}-{n}{path.suffix}")
    path.rename(aside)
    return aside


def _checked(data: dict) -> Settings:
    """Settings from the file's data, each value of the wrong kind set to its default."""
    known = {f.name for f in fields(Settings)} - {"extra"}
    s = Settings(**{k: v for k, v in data.items() if k in known})
    s.extra = {k: v for k, v in data.items() if k not in known}
    s.download_workers = clamp_workers(s.download_workers)
    s.canvas_requests = clamp_requests(s.canvas_requests)
    if not isinstance(s.quiz_library, str):
        s.quiz_library = ""
    if not isinstance(s.rubric_library, str):
        s.rubric_library = ""
    if not isinstance(s.shared_chats, list):
        s.shared_chats = []
    if not isinstance(s.prompt_folder, str):
        s.prompt_folder = ""
    if not isinstance(s.rubric_choices, dict):
        s.rubric_choices = {}
    if not isinstance(s.last_grading, dict):
        s.last_grading = {}
    if not isinstance(s.grade_summary_open, bool):
        s.grade_summary_open = True
    if not isinstance(s.grade_files_open, bool):
        s.grade_files_open = True
    if s.grade_layout not in GRADE_LAYOUTS:
        s.grade_layout = "columns"
    if not isinstance(s.sidebar_collapsed, bool):
        s.sidebar_collapsed = False
    if s.media_rate not in MEDIA_RATES:
        s.media_rate = 1.0
    if not isinstance(s.open_first, dict):
        s.open_first = {}
    if not isinstance(s.open_first_default, list):
        s.open_first_default = []
    if not isinstance(s.late_policies, dict):
        s.late_policies = {}
    if not isinstance(s.window_geometry, str):
        s.window_geometry = ""
    if not isinstance(s.submission_roots, dict):
        s.submission_roots = {}
    if not isinstance(s.submission_folders, dict):
        s.submission_folders = {}
    if not isinstance(s.model_connections, list):
        s.model_connections = []
    if not isinstance(s.last_models, dict) or \
            not all(isinstance(v, dict) for v in s.last_models.values()):
        s.last_models = {}
    return s


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    path = Path(path) if path else settings_path()
    data = {k: v for k, v in asdict(settings).items() if k != "extra"}
    data = {**settings.extra, **data}
    if "token" in data:                              # belt and braces
        raise ValueError("the token is never written to settings")
    from painter.storage.atomic import atomic_write
    with atomic_write(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    return path


# ---- how grade files are named (Build grading templates; defaults in Settings) ----
NAMING_DEFAULTS = {"prefix": "short", "term": True}


def naming_defaults(settings: Settings) -> dict:
    """The prefix style and AY/semester choice for a course with none of its own."""
    d = dict(NAMING_DEFAULTS)
    d.update({k: v for k, v in (settings.grade_naming or {}).items() if k in d})
    return d


def course_naming(settings: Settings, course_id) -> dict:
    """{"prefix", "term", "bases"} for one course: its own choices over the defaults."""
    own = (settings.course_naming or {}).get(str(course_id)) or {}
    d = naming_defaults(settings)
    d.update({k: own[k] for k in ("prefix", "term") if k in own})
    d["bases"] = dict(own.get("bases") or {})
    return d
