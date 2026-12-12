"""Write painter/<name>.txt: each input with updates.json applied by Painter's own
grade-file editing (grade_edits.edited_text). The retired browser grader read
these back (page/*.reads-painter.json).
Inputs Painter refuses are skipped. tests/test_grade_file_contract.py checks
that these files still match what Painter writes.

    python tests/golden/grade_files/make_painter_exports.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from painter.services.grade_edits import Edit, edited_text          # noqa: E402
from painter.services.grade_files import GradeFileError             # noqa: E402

BOM = "﻿"


def painter_export(name: str, updates: dict) -> str | None:
    """The input with its updates applied, or None if Painter refuses the input."""
    path = HERE / "inputs" / name
    raw = path.read_bytes().decode("utf-8")
    bom = raw.startswith(BOM)
    edits = [Edit(f"id:{sid}", u["grade"], u["comments"]) for sid, u in updates.items()]
    try:
        text = edited_text(path, raw[1:] if bom else raw, edits)
    except GradeFileError:
        return None
    return (BOM if bom else "") + text


def main() -> None:
    updates = json.loads((HERE / "updates.json").read_text(encoding="utf-8"))
    for name in sorted(p.name for p in (HERE / "inputs").glob("*.txt")):
        text = painter_export(name, updates.get(name, {}))
        if text is not None:
            (HERE / "painter" / name).write_bytes(text.encode("utf-8"))


if __name__ == "__main__":
    main()
