"""Write the edit operations that rebuild a golden rubric from blank (rubric
authoring R1a). Run once per rubric; the .ops.json files are checked in and
tests/test_rubric_rebuild.py applies them with painter.rubric.edit.

    python tests/golden/rubrics/authoring/make_ops.py si105-usma-dashboard

Codes are added in number order with the ids next_code() hands out (the
"made" field says which id each step must make), then put in the rubric's
order with move(), as an instructor who added partial-credit codes later and
placed them beside the full ones would. Rules and former codes come last.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))

from painter.rubric.edit import convert  # noqa: E402

ADD_FIELDS = ("covers", "zeroes_category", "review_flag", "desc", "example", "note", "tags",
              "objective")


def ops_for(doc: dict) -> list[dict]:
    rules = doc.get("deduction_rules") or {}
    ops = [{"op": "new_rubric", "args": {"rubric_id": doc["id"], "title": doc["title"],
                                         "total_points": doc.get("total_points"),
                                         "minimum": rules.get("minimum"),
                                         "increment": rules.get("increment")},
            "made": doc["id"]}]
    if doc.get("notes"):
        ops.append({"op": "set_field", "args": {"where": ["rubric"], "name": "notes",
                                                "value": doc["notes"]}})
    for cat in doc["categories"]:
        ops += _category_ops(cat)
    for cat in doc["categories"]:
        for name in ("exclusive", "limits"):
            if cat.get(name):
                ops.append({"op": "set_field", "args": {"where": ["category", cat["id"]],
                                                        "name": name, "value": cat[name]}})
        for code in cat["codes"]:
            if code.get("aliases"):
                ops.append({"op": "set_field", "args": {"where": ["code", code["code"]],
                                                        "name": "aliases",
                                                        "value": code["aliases"]}})
    return ops


def _category_ops(cat: dict) -> list[dict]:
    cid = cat["id"]
    args = {"name": cat["name"], "scoring": cat["scoring"]}
    if "cap" in cat:
        args["cap"] = cat["cap"]
    ops = [{"op": "add_category", "args": args, "made": cid}]
    for name in ("tags", "objective"):
        if cat.get(name):
            ops.append({"op": "set_field", "args": {"where": ["category", cid], "name": name,
                                                    "value": cat[name]}})
    for sub in cat.get("subcategories", []):
        ops.append({"op": "add_subcategory", "args": {"cid": cid, "name": sub["name"],
                                                      "cap": sub.get("cap"),
                                                      "sid": sub["id"]}, "made": sub["id"]})
    number = re.compile(re.escape(cid) + r"(\d+)$")
    by_number = sorted(cat["codes"], key=lambda c: int(number.match(c["code"]).group(1)))
    for code in by_number:
        extra = {k: code[k] for k in ADD_FIELDS if k in code}
        ops.append({"op": "add_code", "args": {"cid": cid, "name": code["name"],
                                               "deduction": code["deduction"],
                                               "sub": code.get("sub"), **extra},
                    "made": code["code"]})
    order = [c["code"] for c in by_number]
    for i, code in enumerate(c["code"] for c in cat["codes"]):
        if order[i] != code:
            order.remove(code)
            order.insert(i, code)
            ops.append({"op": "move", "args": {"where": ["code", code], "index": i}})
    return ops


def main(name: str) -> None:
    source = HERE.parent / f"{name}.json"
    doc = convert(source.read_text(encoding="utf-8")).doc
    out = HERE / f"{name}.ops.json"
    out.write_text(json.dumps(ops_for(doc), indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8", newline="\n")
    print(f"wrote {out.relative_to(HERE.parents[3])}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        main(arg)
