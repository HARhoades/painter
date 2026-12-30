"""Draft vs Canvas: what a push would do (plan section 3). No I/O here.

Three versions are compared, per question and for the quiz itself:
- local: the draft now, as Painter would send it;
- remote: what Canvas holds now;
- the binding's snapshot from the last push: "pushed" (what Painter sent)
  and "remote" (what Canvas held right after, once verified).

local != pushed means the draft changed; remote != the snapshot's remote means
someone changed it in Canvas. Comparing like with like (Painter's payload with
Painter's, Canvas's with Canvas's) keeps keys Canvas adds on save from looking
like edits.

"unverified" is a payload sent but not read back yet, written before it is
sent. If a push is interrupted, settle() compares Canvas with it: Canvas has
it (done), Canvas is as it was before (it never arrived; still to send), or
Canvas holds something else, which may be Canvas tidying the text or somebody's
edit. Only that last one is left as UNVERIFIED, for the user to decide.

Images: a draft refers to media/<file>. For a course, images already uploaded
(the binding's "media") are swapped for their Canvas address; one not uploaded
yet becomes "painter-media:<path>", which never matches anything, so the
question shows as changed until the push uploads it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import copy
import html
import re

from painter.quiz.changes import changes
from painter.quiz.document import quiz_to_canvas
from painter.quiz.items import SERVER_ITEM_KEYS, item_to_canvas, read_only
from painter.quiz.media import is_local

PENDING = "painter-media:"
SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]*)(")')

# Item states (plan section 3.3)
UNCHANGED, ADD, CHANGE, CANVAS_CHANGED, CONFLICT = (
    "unchanged", "add", "change", "changed in Canvas", "conflict")
UNVERIFIED = "sent, not checked"
DELETE, DELETED_IN_CANVAS, CANVAS_ONLY, CANT_CREATE = (
    "delete", "deleted in Canvas", "Canvas only", "can't be created")


# What a push can do to a question when it's selected (changed in Canvas,
# conflict: the draft replaces it; deleted in Canvas: added again).
PUSHABLE = (ADD, CHANGE, CONFLICT, CANVAS_CHANGED, UNVERIFIED, DELETE, DELETED_IN_CANVAS)


# ---- normalizing ----------------------------------------------------------------
# A character reference (&nbsp; &#160; &#xA0; &rsquo;…). Canvas writes some
# characters as references that Painter sends as the characters themselves
# (a non-breaking space comes back as &nbsp;), so both are read as the
# character before comparing. The five that mean markup (< > & " ') stay as
# references: decoding them could turn text into tags.
CHAR_REF = re.compile(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
MARKUP_CHARS = set('<>&"\'')


def _char(m: re.Match) -> str:
    ch = html.unescape(m.group(0))
    return m.group(0) if ch == m.group(0) or ch in MARKUP_CHARS else ch


def _norm_html(s: str) -> str:
    """Text as compared: character references read as their characters, then
    whitespace (spaces, non-breaking spaces, line breaks) collapsed."""
    return " ".join(CHAR_REF.sub(_char, s).split())


def canon(value):
    """A payload compared as values: whitespace in text collapsed, 2.0 == 2,
    server-only keys and empty feedback dropped."""
    if isinstance(value, dict):
        return {k: canon(v) for k, v in sorted(value.items())
                if k not in SERVER_ITEM_KEYS and v not in (None, "", {}, [])}
    if isinstance(value, list):
        return [canon(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = _norm_html(value)
        # "657980" == 657980, but "0101" is an answer of its own, not 101.
        number = text.isascii() and text.isdigit() and len(text) < 16 and \
            (text == "0" or text[0] != "0")
        return int(text) if number else text
    return value


def covers(sent, got) -> bool:
    """Every value Painter sent is what Canvas has (Canvas may add keys).
    Both sides are compared after canon()."""
    sent, got = canon(sent), canon(got)
    return _covers(sent, got)


def _covers(sent, got) -> bool:
    if isinstance(sent, dict):
        return isinstance(got, dict) and all(_covers(v, got.get(k)) for k, v in sent.items())
    if isinstance(sent, list):
        return isinstance(got, list) and len(sent) == len(got) and \
            all(_covers(a, b) for a, b in zip(sent, got))
    return sent == got


def differences(sent, got, where: str = "") -> list[str]:
    """Where got doesn't cover sent, as dotted paths (for the verify report)."""
    sent, got = canon(sent), canon(got)
    if isinstance(sent, dict) and isinstance(got, dict):
        out = []
        for k, v in sent.items():
            out += differences(v, got.get(k), f"{where}.{k}" if where else k)
        return out
    return [] if covers(sent, got) else [where or "(value)"]


# ---- images -------------------------------------------------------------------------
def local_media(obj) -> set[str]:
    """Every media/ path an item (or the quiz) uses: in HTML and as a hot spot image."""
    found: set[str] = set()

    def walk(v, key=""):
        if isinstance(v, str):
            found.update(m.group(2) for m in SRC.finditer(v) if is_local(m.group(2)))
            if key == "image_file" and is_local(v):
                found.add(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                if k not in ("canvas_extra", "canvas_item"):
                    walk(x, k)
        elif isinstance(v, list):
            for x in v:
                walk(x, key)
    walk(obj)
    return found


def with_media(obj, media: dict, hashes: dict | None = None, hotspot: dict | None = None):
    """A copy of obj with media/ images swapped for their Canvas copies.
    media: path -> {"url", "sha256"} for images in text (course files);
    hotspot: the same for hot spot images (uploaded through the quiz API);
    hashes: path -> the file's sha256 now (an upload of an older version of the
    file doesn't count)."""
    def url(path: str, uploads: dict) -> str:
        up = uploads.get(path) or {}
        same = hashes is None or up.get("sha256") == hashes.get(path)
        return up["url"] if up.get("url") and same else PENDING + path

    def walk(v):
        if isinstance(v, str):
            return SRC.sub(lambda m: m.group(1) + (url(m.group(2), media)
                                                   if is_local(m.group(2)) else m.group(2))
                           + m.group(3), v)
        if isinstance(v, dict):
            out = {k: (x if k in ("canvas_extra", "canvas_item") else walk(x))
                   for k, x in v.items()}
            if is_local(out.get("image_file")):        # hot spot
                out["image_url"] = url(out["image_file"], hotspot or {})
            return out
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v
    return walk(copy.deepcopy(obj))


def hotspot_media(obj) -> set[str]:
    """media/ paths used as hot spot images (uploaded through the quiz API)."""
    found: set[str] = set()

    def walk(v):
        if isinstance(v, dict):
            if is_local(v.get("image_file")):
                found.add(v["image_file"])
            for k, x in v.items():
                if k not in ("canvas_extra", "canvas_item"):
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(obj)
    return found


def item_payload(item: dict, binding: dict, hashes: dict | None = None) -> dict:
    """The item as Painter sends it to this course (images swapped)."""
    return item_to_canvas(with_media(item, binding.get("media") or {}, hashes,
                                     binding.get("hotspot_media") or {}))


def quiz_payload(doc: dict, binding: dict, hashes: dict | None = None) -> dict:
    """The quiz (no items) as Painter sends it to this course."""
    bare = with_media({k: v for k, v in doc.items() if k != "items"},
                      binding.get("media") or {}, hashes)
    bare["items"] = doc.get("items") or []           # the points total is their sum
    return quiz_to_canvas(bare, binding.get("assignment_group_id"))


def remote_item_payload(qi: dict) -> dict:
    """A Canvas item, as compared (no id, position or status)."""
    return {k: copy.deepcopy(v) for k, v in qi.items() if k not in SERVER_ITEM_KEYS}


# ---- the comparison -------------------------------------------------------------------
@dataclass
class ItemDiff:
    state: str
    item_id: str | None             # the draft card's id (None: Canvas only)
    canvas_id: str | None           # Canvas's id (None: not in Canvas yet)
    label: str = ""
    fields: list[str] = field(default_factory=list)   # payload paths that differ
    selected: bool = True           # what a push does by default
    in_painter: list[str] = field(default_factory=list)   # changed since the push, in words
    in_canvas: list[str] = field(default_factory=list)    # changed in Canvas, in words
    accept: bool = False            # take Canvas's version into the draft (quiz/accept.py)


@dataclass
class QuizDiff:
    quiz: str                        # ADD / CHANGE / UNCHANGED / CANVAS_CHANGED / CONFLICT
    quiz_fields: list[str]
    items: list[ItemDiff]
    moved: bool                      # the questions' order differs in Canvas
    media: list[str]                 # media/ paths to upload first
    quiz_in_painter: list[str] = field(default_factory=list)  # the settings' changes,
    quiz_in_canvas: list[str] = field(default_factory=list)   # in words, on each side
    moved_in_canvas: bool = False    # Canvas's order isn't the one the last push left

    def doing(self) -> list[ItemDiff]:
        return [d for d in self.items if d.selected and d.state in PUSHABLE]

    @property
    def same(self) -> bool:
        return self.quiz == UNCHANGED and not self.moved and \
            all(d.state in (UNCHANGED, CANVAS_ONLY) for d in self.items)


def _changed(a, b) -> bool:
    return canon(a) != canon(b)


def _fields(new: dict, old: dict) -> list[str]:
    """Top-level parts of a payload that differ (entry parts one level down)."""
    new, old = canon(new or {}), canon(old or {})
    out = []
    for k in sorted(set(new) | set(old)):
        if k == "entry" and isinstance(new.get(k), dict):
            out += [f"entry.{x}" for x in sorted(set(new[k]) | set(old.get(k) or {}))
                    if new[k].get(x) != (old.get(k) or {}).get(x)]
        elif new.get(k) != old.get(k):
            out.append(k)
    return out


def sides(state: str, local, pushed, remote, remote_base) -> tuple[list, list]:
    """(changed in Painter, changed in Canvas), in words, for the states that have them."""
    mine = changes(canon(local), canon(pushed)) if state in (CHANGE, CONFLICT) else []
    theirs = changes(canon(remote), canon(remote_base)) \
        if state in (CANVAS_CHANGED, CONFLICT, UNVERIFIED) else []
    return mine, theirs


def classify(local, pushed, remote, remote_base) -> str:
    """One question or the quiz: what changed since the last push."""
    if remote is None:
        return DELETED_IN_CANVAS
    mine = _changed(local, pushed)
    theirs = _changed(remote, remote_base)
    return CONFLICT if mine and theirs else CHANGE if mine else \
        CANVAS_CHANGED if theirs else UNCHANGED


def settle(binding: dict, remote_quiz: dict | None, remote_items: list[dict]) -> bool:
    """After an interrupted push: work out what reached Canvas, and bring the
    binding in line. True if it changed. Whatever stays "unverified" is neither
    what was sent nor what Canvas had before."""
    before = copy.deepcopy(binding)
    by_id = {str(qi.get("id")): remote_item_payload(qi) for qi in remote_items or []}
    items = binding.get("items") or {}
    bound = {str(s.get("canvas_id")) for s in items.values()}
    for item_id, sent in list((binding.get("creating") or {}).items()):
        made = next((c for c, r in by_id.items() if c not in bound and covers(sent, r)), None)
        if made is not None:                      # Canvas made it, but the answer was lost
            items[item_id] = {"canvas_id": made, "pushed": None, "remote": None,
                              "unverified": sent}
            bound.add(made)
        del binding["creating"][item_id]
    for snap in items.values():
        _settle_one(snap, by_id.get(str(snap.get("canvas_id"))), snap.get("remote"))
    quiz = binding.get("quiz")
    if quiz and remote_quiz is not None:
        sent = quiz.get("unverified") or quiz.get("pushed") or {}
        base = quiz.get("remote")             # limited, like the view, to what was sent
        _settle_one(quiz, _remote_quiz_view(remote_quiz, sent),
                    None if base is None else {k: base.get(k) for k in sent})
    return binding != before


def _settle_one(snap: dict, remote: dict | None, base: dict | None) -> None:
    sent = snap.get("unverified")
    if sent is None and base is None:             # a record from before "unverified"
        sent = snap.get("pushed")
    if remote is None or sent is None:
        return
    if covers(sent, remote):
        snap.update(pushed=sent, remote=remote)
        snap.pop("unverified", None)
    elif base is not None and not _changed(remote, base):
        snap.pop("unverified", None)              # it never arrived
    else:
        snap["unverified"] = sent


def state_of(local, snap: dict, remote) -> tuple[str, dict | None, dict | None]:
    """(state, what Painter sent, what Canvas had after) for one question or the quiz."""
    if remote is not None and snap.get("unverified") is not None:
        return UNVERIFIED, snap["unverified"], snap["unverified"]
    pushed, base = snap.get("pushed"), snap.get("remote")
    state = classify(local, pushed, remote, base)
    if state == CONFLICT and _same_change(local, pushed, remote, base):
        state = UNCHANGED                         # both sides made the same change
    return state, pushed, base


def _paths(value, where: str = "") -> set[str]:
    if not isinstance(value, dict):
        return {where}
    return set().union(*(_paths(v, f"{where}.{k}") for k, v in value.items()), {where})


def _same_change(local, pushed, remote, base) -> bool:
    """Canvas holds all of local, and no more than the keys it had added before
    (so something cleared here but not there still counts as a difference)."""
    if not covers(local, remote):
        return False
    added = _paths(canon(remote)) - _paths(canon(local))
    return added <= _paths(canon(base or {})) - _paths(canon(pushed or {}))


def creatable(item: dict) -> bool:
    """Canvas's API creates only question items: not stimuli or bank entries."""
    return not read_only(item) or (item.get("body") or {}).get(
        "canvas_item", {}).get("entry_type") == "Item"


# ---- building the comparison ------------------------------------------------------------
def _remote_quiz_view(remote_quiz: dict | None, local: dict) -> dict | None:
    """Canvas's quiz, limited to what Painter sends (it returns more)."""
    if remote_quiz is None:
        return None
    return {k: copy.deepcopy(remote_quiz.get(k)) for k in local}


def _quiz_state(doc, binding, remote_quiz, hashes, overwrite) -> tuple:
    """(state, fields, selected, (in Painter, in Canvas))."""
    local = quiz_payload(doc, binding, hashes)
    snap = binding.get("quiz") or {}
    if not binding.get("assignment_id") or remote_quiz is None:
        return ADD, [], True, ([], [])
    remote = _remote_quiz_view(remote_quiz, local)
    state, pushed, base = state_of(local, snap, remote)
    fields = _fields(local, pushed or {}) if state in (CHANGE, CONFLICT) else \
        _fields(remote, base or {}) if state in (CANVAS_CHANGED, UNVERIFIED) else []
    both = sides(state, local, pushed, remote, base)
    return state, fields, state == CHANGE or (state == CONFLICT and overwrite), both


def _item_diff(n, item, binding, remote_items, hashes, overwrite, recreate) -> ItemDiff:
    from painter.quiz.validate import card_label
    label = card_label(n, item)
    snap = (binding.get("items") or {}).get(item["id"])
    if not snap:
        ok = creatable(item)
        return ItemDiff(ADD if ok else CANT_CREATE, item["id"], None, label, selected=ok)
    remote = remote_items.get(str(snap.get("canvas_id")))
    if remote is None:
        return ItemDiff(DELETED_IN_CANVAS, item["id"], snap.get("canvas_id"), label,
                        selected=recreate and creatable(item))
    local = item_payload(item, binding, hashes)
    mine = remote_item_payload(remote)
    state, pushed, base = state_of(local, snap, mine)
    fields = _fields(local, pushed or {}) if state in (CHANGE, CONFLICT) else \
        _fields(mine, base or {}) if state in (CANVAS_CHANGED, UNVERIFIED) else []
    sel = state == CHANGE or (state in (CONFLICT, CANVAS_CHANGED, UNVERIFIED) and overwrite)
    mine_words, theirs_words = sides(state, local, pushed, mine, base)
    return ItemDiff(state, item["id"], snap.get("canvas_id"), label, fields, sel,
                    mine_words, theirs_words)


def desired_order(doc: dict, binding: dict) -> list[str]:
    """Canvas ids of the draft's questions that are in Canvas, in the draft's order."""
    items = binding.get("items") or {}
    return [str(items[i["id"]]["canvas_id"]) for i in doc.get("items") or []
            if i["id"] in items and items[i["id"]].get("canvas_id") is not None]


def compare(doc: dict, binding: dict, remote_quiz: dict | None, remote_items: list[dict],
            hashes: dict, overwrite: bool = False, recreate: bool = False) -> QuizDiff:
    """What a push of doc to the binding's course would do."""
    by_id = {str(qi.get("id")): qi for qi in remote_items or []}
    state, qfields, _, (q_mine, q_theirs) = _quiz_state(doc, binding, remote_quiz, hashes,
                                                         overwrite)
    diffs = [_item_diff(n, it, binding, by_id, hashes, overwrite, recreate)
             for n, it in enumerate(doc.get("items") or [], start=1)]
    present = {i["id"] for i in doc.get("items") or []}
    bound = set()
    for item_id, snap in (binding.get("items") or {}).items():
        cid = str(snap.get("canvas_id"))
        bound.add(cid)
        if item_id not in present and cid in by_id:
            diffs.append(ItemDiff(DELETE, item_id, cid, f"removed from the draft (Canvas "
                                  f"item {cid})"))
    for cid, qi in by_id.items():
        if cid not in bound:
            title = ((qi.get("entry") or {}).get("title") or qi.get("entry_type") or "")
            diffs.append(ItemDiff(CANVAS_ONLY, None, cid, f"Canvas item {cid} {title}".strip(),
                                  selected=False))
    order = [cid for cid in desired_order(doc, binding) if cid in by_id]
    remote_order = [str(qi.get("id")) for qi in sorted(
        remote_items or [], key=lambda q: q.get("position") or 0) if str(qi.get("id")) in order]
    media = sorted(p for p in local_media(doc) if p in hashes)
    left = [c for c in binding.get("order") or [] if c in order]     # by the last push
    seen = [c for c in remote_order if c in left]
    return QuizDiff(state, qfields, diffs, order != remote_order, media, q_mine, q_theirs,
                    bool(left) and seen != left)
