"""Formula: a numeric answer computed from variables that differ per student.
Canvas slug: formula.

Canvas doesn't compute the answers: it stores a set of generated solutions
(each a value per variable and the formula's result) and gives students one of
them. Painter generates them with generate_solutions() and keeps a fingerprint
of what they were made from, so the checks notice when the formula, the
variables or the count change and the solutions are out of date.

Formulas are evaluated by evaluate(): numbers, the variables, + - * / ^ (or
**) and %, brackets, and the functions in FUNCTIONS. Nothing else runs.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import operator
import random
import re

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded

SLUG = "formula"
LABEL = "Formula"
DESCRIPTION = "Each student gets their own numbers; the answer is worked out from a formula."

FIELDS = (
    Field("formula", "text", "Formula",
          "Use the variables' names, for example 2 * x + y. Allowed: + - * / ^ %, brackets, "
          "and sqrt, abs, sin, cos, tan, asin, acos, atan, ln, log, exp, floor, ceil, round, "
          "pi, e.", required=True),
    Field("variables", "variable_list", "Variables",
          "Each variable gets a random value between its minimum and maximum, with this "
          "many decimal places.", required=True),
    Field("margin", "text", "Answers are right within", "0 means it must be exact."),
    Field("margin_type", "enum", "Margin is", options=(
        ("absolute", "A number (±)"), ("percent", "A percent (±%)"))),
    Field("answer_count", "int", "Number of different solutions", "Between 1 and 200."),
    Field("solutions", "formula_solutions", "Solutions",
          "Generate them after setting the formula and variables."),
)

FUNCTIONS = {"sqrt": math.sqrt, "abs": abs, "sin": math.sin, "cos": math.cos,
             "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
             "ln": math.log, "log": math.log10, "exp": math.exp, "floor": math.floor,
             "ceil": math.ceil, "round": round}
CONSTANTS = {"pi": math.pi, "e": math.e}
BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def default_body() -> dict:
    return {"formula": "", "variables": [{"name": "x", "min": "1", "max": "10",
                                          "precision": 0}],
            "margin": "0", "margin_type": "absolute", "answer_count": 10,
            "solutions": [], "solutions_for": None}


# ---- the formula ------------------------------------------------------------------
def parse(formula: str) -> ast.Expression:
    """The formula as a checked syntax tree; ValueError says what's wrong."""
    text = str(formula or "").replace("^", "**").strip()
    if not text:
        raise ValueError("the formula is empty")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        raise ValueError("the formula can't be read; check its brackets and operators")
    for node in ast.walk(tree):
        ok = isinstance(node, (ast.Expression, ast.Constant, ast.Name, ast.Load,
                               ast.BinOp, ast.UnaryOp, ast.Call, *BINARY, *UNARY))
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float)):
            ok = False
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name)
                                               and node.func.id in FUNCTIONS
                                               and not node.keywords):
            raise ValueError("the formula uses a function Painter doesn't know")
        if not ok:
            raise ValueError("the formula uses something other than numbers, variables, "
                             "operators and functions")
    return tree


def names_in(formula: str) -> set[str]:
    """The variable names a formula uses (functions and pi, e left out)."""
    tree = parse(formula)
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - calls - set(CONSTANTS)


def evaluate(formula: str, values: dict) -> float:
    def run(node):
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return values[node.id] if node.id in values else CONSTANTS[node.id]
        if isinstance(node, ast.BinOp):
            return BINARY[type(node.op)](run(node.left), run(node.right))
        if isinstance(node, ast.UnaryOp):
            return UNARY[type(node.op)](run(node.operand))
        return FUNCTIONS[node.func.id](*[run(a) for a in node.args])
    out = run(parse(formula))
    if isinstance(out, complex) or not math.isfinite(out):
        raise ValueError("no real answer")
    return float(out)


def number_text(x: float) -> str:
    """A result as Canvas stores it: "-93", "2.5", up to 10 significant digits."""
    return str(int(x)) if float(x).is_integer() and abs(x) < 1e15 else format(x, ".10g")


# ---- solutions ---------------------------------------------------------------------
def fingerprint(body: dict) -> str:
    """What the solutions were generated from."""
    what = [str(body.get("formula") or ""), body.get("variables") or [],
            body.get("answer_count")]
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]


def _draw(v: dict, rng: random.Random) -> tuple[str, float]:
    lo, hi, p = float(v["min"]), float(v["max"]), int(v.get("precision") or 0)
    x = round(rng.uniform(lo, hi), p)
    return (f"{x:.{p}f}" if p > 0 else str(int(round(x)))), x


def generate_solutions(body: dict, seed=None) -> list[dict]:
    """answer_count solutions; draws that give no real answer (dividing by zero,
    sqrt of a negative...) are skipped. ValueError if too many are."""
    count, rng = int(body.get("answer_count") or 0), random.Random(seed)
    out, tries = [], 0
    while len(out) < count:
        tries += 1
        if tries > count * 50 + 100:
            raise ValueError("most values give no answer (dividing by zero, a square root "
                             "of a negative...); change the formula or the ranges")
        drawn = [(v["name"], *_draw(v, rng)) for v in body.get("variables") or []]
        try:
            result = evaluate(body.get("formula"), {n: x for n, _, x in drawn})
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        out.append({"inputs": [{"name": n, "value": t} for n, t, _ in drawn],
                    "output": number_text(result)})
    return out


def regenerate(body: dict, seed=None) -> None:
    """Fill in body's solutions now (and their fingerprint)."""
    body["solutions"] = generate_solutions(body, seed)
    body["solutions_for"] = fingerprint(body)


# ---- checks -------------------------------------------------------------------------
def _num(text) -> float | None:
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def _check_variables(body: dict, problems) -> set:
    names = set()
    for n, v in enumerate(body.get("variables") or [], start=1):
        name = str(v.get("name") or "")
        if not NAME.match(name) or name in FUNCTIONS or name in CONSTANTS:
            problems("variables", f"variable {n}: the name is letters, digits and _, "
                     "starting with a letter, and not a function's name")
        elif name in names:
            problems("variables", f"two variables are called {name}")
        names.add(name)
        lo, hi = _num(v.get("min")), _num(v.get("max"))
        if lo is None or hi is None:
            problems("variables", f"variable {name or n}: minimum and maximum are numbers")
        elif lo > hi:
            problems("variables", f"variable {name or n}: the minimum is more than the maximum")
        p = v.get("precision")
        if not isinstance(p, int) or isinstance(p, bool) or not 0 <= p <= 10:
            problems("variables", f"variable {name or n}: decimal places is 0 to 10")
    return names


def check(body: dict, points, problems) -> None:
    names = _check_variables(body, problems)
    if not body.get("variables"):
        problems("variables", "needs at least one variable")
    try:
        unknown = names_in(body.get("formula")) - names
        if unknown:
            problems("formula", "uses names that aren't variables: " + ", ".join(sorted(unknown)))
    except ValueError as e:
        problems("formula", str(e))
    if _num(body.get("margin")) is None or _num(body.get("margin")) < 0:
        problems("margin", "is a number, 0 or more")
    if body.get("margin_type") not in ("absolute", "percent"):
        problems("margin_type", "is a number or a percent")
    count = body.get("answer_count")
    if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= 200:
        problems("answer_count", "is a whole number from 1 to 200")
    if not body.get("solutions"):
        problems("solutions", "generate the solutions")
    elif body.get("solutions_for") != fingerprint(body):
        problems("solutions", "the formula, variables or count changed since the "
                 "solutions were made: generate them again")


# ---- Canvas -------------------------------------------------------------------------
VALUE_KEYS = {"formula", "numeric", "variables", "answer_count", "generated_solutions"}


def encode(body: dict) -> Encoded:
    extra = body.get("canvas_extra") or {}
    numeric = {**(extra.get("numeric") or {}), "type": body.get("numeric_type") or
               "marginOfError", "margin": str(body.get("margin") or "0"),
               "margin_type": body.get("margin_type") or "absolute"}
    variables = [{"name": v.get("name") or "", "min": str(v.get("min") or "0"),
                  "max": str(v.get("max") or "0"), "precision": v.get("precision") or 0}
                 for v in body.get("variables") or []]
    value = {**(extra.get("value") or {}), "formula": body.get("formula") or "",
             "numeric": numeric, "variables": variables,
             "answer_count": str(body.get("answer_count") or ""),
             "generated_solutions": body.get("solutions") or []}
    return Encoded(interaction_data={}, properties={}, scoring_data={"value": value},
                   scoring_algorithm="Numeric")


def editable_entry(entry: dict) -> bool:
    value = (entry.get("scoring_data") or {}).get("value")
    return isinstance(value, dict) and isinstance(value.get("variables"), list)


def decode(entry: dict) -> dict:
    value = (entry.get("scoring_data") or {}).get("value") or {}
    numeric = value.get("numeric") or {}
    try:
        count = int(str(value.get("answer_count")).strip())
    except ValueError:
        count = len(value.get("generated_solutions") or [])
    body = {"formula": value.get("formula") or "",
            "variables": [{"name": v.get("name") or "", "min": str(v.get("min", "")),
                           "max": str(v.get("max", "")), "precision": v.get("precision") or 0}
                          for v in value.get("variables") or [] if isinstance(v, dict)],
            "margin": str(numeric.get("margin", "0")),
            "margin_type": numeric.get("margin_type") or "absolute",
            "answer_count": count, "solutions": value.get("generated_solutions") or []}
    if numeric.get("type") not in (None, "marginOfError"):
        body["numeric_type"] = numeric["type"]
    extra = {"value": {k: v for k, v in value.items() if k not in VALUE_KEYS},
             "numeric": {k: v for k, v in numeric.items()
                         if k not in ("type", "margin", "margin_type")}}
    extra = {k: v for k, v in extra.items() if v}
    if extra:
        body["canvas_extra"] = extra
    body["solutions_for"] = fingerprint(body)
    return body
