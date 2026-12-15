"""New Quizzes authoring on top of conftest's FakeCanvas: quizzes, items,
positions, media and file uploads, assignment groups. In memory only.

Canvas-like habits it copies: ids come back as strings, items gain keys
Painter didn't send, a new item at a position pushes the others down, and
(optionally) updating a published quiz unpublishes it (a known Canvas issue).
"""
from __future__ import annotations

import copy
import json

from conftest import FILES, make_response

Q = "/api/quiz/v1/courses/100/quizzes"
A = "/api/v1/courses/100"


class FakeNewQuizzes:
    def __init__(self, fake):
        self.fake = fake
        self.quizzes: dict[str, dict] = {}
        self.items: dict[str, list[dict]] = {}
        self.groups = [{"id": 31, "name": "Assignments"}]
        self.files: list[dict] = []
        self.unpublish_on_update = False
        self.rewrite = None              # callable(item) -> None: Canvas edits what it stores
        self.fail_titles: set[str] = set()   # items with these titles fail with a 500
        self.fail_after_making = False       # ...after Canvas made them anyway
        self.writes: list[tuple[str, str]] = []
        self.overrides: dict[str, list[dict]] = {}    # assignment id -> its overrides
        self._next = 9000
        self._api = fake._api
        fake._api = self.api
        fake.file_bodies["/up/hot.png"] = b""

    def nid(self) -> str:
        self._next += 1
        return str(self._next)

    def assignment(self, aid: str) -> dict:
        return next(a for a in self.fake.assignments if str(a["id"]) == aid)

    # ---- routing -----------------------------------------------------------
    def api(self, method, path, params, kw, url):
        body = kw.get("json") or {}
        ok = lambda payload, status=200: make_response(url, status, payload)   # noqa: E731
        if method != "GET":
            self.writes.append((method, path))
        if path == Q and method == "POST":
            return ok(self.create_quiz(body["quiz"]))
        if path.startswith(Q + "/"):
            return self.quiz_route(method, path[len(Q) + 1:].split("/"), body, ok, url)
        if path == f"{A}/assignment_groups":
            if method == "POST":
                g = {"id": len(self.groups) + 31, "name": kw["data"]["name"]}
                self.groups.append(g)
                return ok(g)
            return ok(self.groups)
        if path == f"{A}/files" and method == "POST":
            n = len(self.files) + 1
            f = {"id": 700 + n, "display_name": kw["data"]["name"],
                 "folder": kw["data"]["parent_folder_path"]}
            self.files.append(f)
            self.fake.file_bodies[f"/upload/{n}"] = json.dumps(f).encode()
            return ok({"upload_url": f"{FILES}/upload/{n}", "upload_params": {"key": "v"}})
        if path.startswith(f"{A}/assignments/") and "/overrides" in path:
            return self.override_route(method, path, kw, ok, url)
        if path.startswith(f"{A}/assignments/") and method == "PUT":
            a = self.assignment(path.rsplit("/", 1)[1])
            a["published"] = kw["data"]["assignment[published]"] == "true"
            return ok(a)
        return self._api(method, path, params, kw, url)

    def override_route(self, method, path, kw, ok, url):
        """Assignment overrides: one per section, as Canvas allows."""
        parts = path[len(A) + 1:].split("/")          # assignments, aid, overrides[, oid]
        rows = self.overrides.setdefault(parts[1], [])
        form = {k.split("[")[1].rstrip("]"): v for k, v in (kw.get("data") or {}).items()}
        dates = {k: form[k] or None for k in ("unlock_at", "due_at", "lock_at") if k in form}
        if len(parts) == 3:
            if method == "GET":
                return ok(copy.deepcopy(rows))
            sid = int(form["course_section_id"])
            if any(o["course_section_id"] == sid for o in rows):
                return make_response(url, 400, {"errors": "section already overridden"})
            name = next(x["name"] for x in self.fake.sections if x["id"] == sid)
            o = {"id": int(self.nid()), "assignment_id": int(parts[1]),
                 "course_section_id": sid, "title": name, **dates}
            rows.append(o)
            return ok(copy.deepcopy(o))
        hit = next((o for o in rows if str(o["id"]) == parts[3]), None)
        if hit is None:
            return make_response(url, 404, {"errors": "override not found"})
        if method == "DELETE":
            rows.remove(hit)
        elif method == "PUT":
            hit.update(dates)
        return ok(copy.deepcopy(hit))

    def create_quiz(self, quiz: dict) -> dict:
        aid = self.nid()
        stored = {**copy.deepcopy(quiz), "id": aid, "published": False,
                  "quiz_settings": {**copy.deepcopy(quiz.get("quiz_settings") or {}),
                                    "canvas_added_setting": True}}
        self.quizzes[aid] = stored
        self.items[aid] = []
        self.fake.assignments.append({"id": int(aid), "name": quiz.get("title"),
                                      "published": False, "has_submitted_submissions": False,
                                      "points_possible": quiz.get("points_possible")})
        return copy.deepcopy(stored)

    def quiz_route(self, method, parts, body, ok, url):
        aid = parts[0]
        if aid not in self.quizzes:
            return make_response(url, 404, {"errors": "quiz not found"})
        if len(parts) == 1:
            if method == "PATCH":
                q = body["quiz"]
                self.quizzes[aid].update({k: v for k, v in q.items() if k != "quiz_settings"})
                self.quizzes[aid]["quiz_settings"].update(q.get("quiz_settings") or {})
                if self.unpublish_on_update:
                    self.assignment(aid)["published"] = False
            return ok(copy.deepcopy(self.quizzes[aid]))
        items = self.items[aid]
        if parts[1:] == ["items"]:
            if method == "POST":
                if (body["item"].get("entry") or {}).get("title") in self.fail_titles:
                    if self.fail_after_making:
                        self.add_item(items, body["item"])
                    return make_response(url, 500, {"errors": "boom"})
                return ok(self.add_item(items, body["item"]))
            return ok([copy.deepcopy(i) for i in sorted(items, key=lambda i: i["position"])])
        if parts[1:] == ["items", "media_upload_url"]:
            return ok({"url": f"{FILES}/up/hot.png?signature=abc"})
        hit = next((i for i in items if i["id"] == parts[2]), None)
        if hit is None:
            return make_response(url, 404, {"errors": "item not found"})
        if method == "DELETE":
            items.remove(hit)
            self.renumber(items)
            return ok({})
        if method == "PATCH":
            new = body["item"]
            if "position" in new:
                self.move(items, hit, new["position"])
            hit.update({k: copy.deepcopy(v) for k, v in new.items() if k != "position"})
        return ok(copy.deepcopy(hit))

    # ---- items ----------------------------------------------------------------
    def add_item(self, items: list, item: dict) -> dict:
        new = {**copy.deepcopy(item), "id": self.nid(), "status": "mutable",
               "stimulus_quiz_entry_id": None}
        pos = item.get("position") or len(items) + 1
        new["position"] = pos
        for i in items:
            if i["position"] >= pos:
                i["position"] += 1
        if self.rewrite:
            self.rewrite(new)
        items.append(new)
        self.renumber(items)
        return copy.deepcopy(new)

    def move(self, items: list, item: dict, pos: int) -> None:
        order = sorted(items, key=lambda i: i["position"])
        order.remove(item)
        order.insert(pos - 1, item)
        for n, i in enumerate(order, start=1):
            i["position"] = n

    def renumber(self, items: list) -> None:
        for n, i in enumerate(sorted(items, key=lambda i: i["position"]), start=1):
            i["position"] = n

    def order(self, aid: str) -> list[str]:
        return [i["entry"].get("title") or i["entry"].get("item_body", "")
                for i in sorted(self.items[aid], key=lambda i: i["position"])]
