"""CSV files, with one encoding policy.

Every CSV Painter writes is UTF-8 with a BOM (so Excel shows accented names
correctly) and is written atomically. Reading accepts files with or
without a BOM.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Iterable, Sequence

from painter.storage.atomic import atomic_write

ENCODING = "utf-8-sig"

CsvError = csv.Error


def write_csv(path: Path, columns: Sequence[str], rows: Iterable) -> Path:
    """Write a header and rows. Rows are dicts keyed by column (missing keys
    are left blank, unknown keys are an error) or sequences in column order."""
    rows = list(rows)
    with atomic_write(path, "w", newline="", encoding=ENCODING) as fh:
        if rows and not isinstance(rows[0], dict):
            w = csv.writer(fh)
            w.writerow(columns)
            w.writerows(rows)
        else:
            w = csv.DictWriter(fh, fieldnames=list(columns), restval="")
            w.writeheader()
            w.writerows(rows)
    return Path(path)


def csv_text(columns: Sequence[str], rows: Iterable[dict]) -> str:
    """The same as text, to be shown or sent rather than saved: no BOM, plain line ends."""
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(columns), restval="", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def preview_rows(text: str, tab_separated: bool, limit: int) -> tuple[list[list[str]], bool]:
    """Up to limit rows after the header from CSV text (the delimiter guessed
    unless tab_separated), and whether there were more."""
    delimiter = "\t"
    if not tab_separated:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], ",;\t|").delimiter
        except csv.Error:
            delimiter = ","
    rows, more = [], False
    for i, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter)):
        if i > limit:
            more = True
            break
        rows.append(row)
    return rows, more


def read_table(path: Path) -> list[list[str]]:
    """Every row, header included, as lists of strings."""
    with open(path, newline="", encoding=ENCODING) as fh:
        return list(csv.reader(fh))


def read_records(path: Path) -> tuple[list[str], list[dict]]:
    """(column names, rows as dicts keyed by column name)."""
    with open(path, newline="", encoding=ENCODING) as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows
