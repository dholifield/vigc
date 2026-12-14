"""Pure parsing / evaluation logic for GraphCalc (no Qt imports).

analyze(texts) turns the list of row strings into a list of Row objects.
Everything numeric afterwards (sampling curves, evaluating values, hover
snapping) is done with the helpers at the bottom, given the slider values.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import numpy as np
import sympy as sp
from sympy.core.function import AppliedUndef
from sympy.parsing.sympy_parser import (
    auto_number, auto_symbol, convert_xor, implicit_multiplication_application,
    parse_expr, repeated_decimals,
)

X = sp.Symbol("x")
RESERVED = {"x", "y", "e"}          # can't be used as variable / function names

# Names usable inside expressions. User definitions are added per parse.
BUILTINS: dict[str, Any] = {
    "pi": sp.pi, "e": sp.E,
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan,
    "asin": sp.asin, "acos": sp.acos, "atan": sp.atan,
    "sinh": sp.sinh, "cosh": sp.cosh, "tanh": sp.tanh,
    "sqrt": sp.sqrt, "abs": sp.Abs, "exp": sp.exp,
    "log": sp.log, "ln": sp.log, "log10": lambda v: sp.log(v, 10),
    "floor": sp.floor, "ceil": sp.ceiling,
}
# parse_expr needs these for the code it generates; no real builtins.
_GLOBALS = {"Integer": sp.Integer, "Float": sp.Float, "Rational": sp.Rational,
            "Symbol": sp.Symbol, "Function": sp.Function, "__builtins__": {}}
_TRANSFORMS = (auto_symbol, repeated_decimals, auto_number,
               implicit_multiplication_application, convert_xor)

_FUNC_RE = re.compile(r"^([A-Za-z])\s*\(\s*([A-Za-z](?:\s*,\s*[A-Za-z])*)\s*\)\s*=(?!=)\s*(.*)$")
_Y_RE = re.compile(r"^y\s*=(?!=)\s*(.*)$")
_X_RE = re.compile(r"^x\s*=(?!=)\s*(.*)$")
_VAR_RE = re.compile(r"^([A-Za-z])\s*=(?!=)\s*(.*)$")


class ParseError(Exception):
    """A user-facing problem with one row."""


@dataclass
class Row:
    text: str
    kind: str = "empty"      # empty | var | func | curve | vline | calc | points | error
    name: str = ""           # var / func name
    expr: Any = None         # sympy expr (curve/calc/var), Lambda (func), [(ex, ey)] (points)
    params: tuple = ()       # slider variables the row depends on, sorted
    fn: Any = None           # curve: fn(x, *params); calc/var: fn(*params); points: [(fx, fy)]
    base: bool = False       # var whose value is a plain number (gets a slider)
    value: float | None = None  # number for base vars
    error: str = ""
    undefined: tuple = ()    # undefined single-letter variables used by this row
    _src: tuple = ()         # internal: classified source
    _state: str = ""         # internal: "", "busy", "done"


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------

def _short(ex: Exception) -> str:
    if isinstance(ex, SyntaxError) or type(ex).__name__ == "TokenError":
        return "syntax error"
    if isinstance(ex, TypeError):
        return "can't evaluate this"
    return (str(ex).split("\n")[0][:60]) or "invalid expression"


def _parse(body: str, local: dict) -> Any:
    body = body.strip()
    if not body:
        raise ParseError("missing expression")
    if "__" in body or re.search(r"\.\s*[A-Za-z_]", body):
        raise ParseError("invalid syntax")
    try:
        return parse_expr(body, local_dict=dict(local), global_dict=dict(_GLOBALS),
                          transformations=_TRANSFORMS)
    except Exception as ex:  # sympy raises many kinds of errors
        raise ParseError(_short(ex)) from None


def _classify(text: str):
    """-> ('empty',) | ('func', name, params, body) | ('var', name, body) | ('curve', body) | ('vline', body) | ('expr', body)"""
    t = text.split("#", 1)[0].strip()                 # '#' starts a comment
    if not t:
        return ("empty",)
    if re.search(r"[<>]", t):
        raise ParseError("inequalities aren't supported")
    if (m := _Y_RE.match(t)):
        return ("curve", m.group(1))
    if (m := _X_RE.match(t)):
        return ("vline", m.group(1))
    if (m := _FUNC_RE.match(t)):
        name, args = m.group(1), tuple(a.strip() for a in m.group(2).split(","))
        if name in RESERVED:
            raise ParseError(f"'{name}' can't be used as a function name")
        if len(set(args)) != len(args) or "e" in args:
            raise ParseError("bad function parameters")
        return ("func", name, args, m.group(3))
    if (m := _VAR_RE.match(t)):
        if m.group(1) in RESERVED:
            raise ParseError(f"'{m.group(1)}' can't be defined (use y = ... or x = ... to plot)")
        return ("var", m.group(1), m.group(2))
    if "=" in t:
        raise ParseError("only 'y = ...', 'x = ...', 'a = 1' and 'f(x) = ...' are supported")
    return ("expr", t)


def _deps(body: str, own_params=()) -> set[str]:
    """Single letters in body that might refer to other rows' definitions."""
    out: set[str] = set()
    for tok in re.findall(r"[A-Za-z]+", body):
        if tok in BUILTINS:
            continue
        out.update(c for c in tok if c not in own_params)
    return out


# --------------------------------------------------------------------------
# analysis
# --------------------------------------------------------------------------

def analyze(texts: list[str]) -> list[Row]:
    """Parse every row; definitions may appear in any order."""
    rows = [Row(t) for t in texts]
    defs: dict[str, Row] = {}
    for row in rows:
        try:
            row._src = _classify(row.text)
        except ParseError as ex:
            _fail(row, str(ex))
            continue
        row.kind = "calc" if row._src[0] == "expr" else row._src[0]
        if row.kind in ("var", "func"):
            row.name = row._src[1]
            if row.name in defs:
                _fail(row, f"'{row.name}' is already defined")
            else:
                defs[row.name] = row
    for row in rows:
        if row.kind not in ("empty", "error"):
            _resolve(row, defs)
    return rows


def _fail(row: Row, msg: str, undefined=()):
    row.kind, row.error, row.undefined = "error", msg, tuple(undefined)
    row.expr = row.fn = None
    row.base = False
    row._state = "done"


def _resolve(row: Row, defs: dict[str, Row]) -> None:
    if row._state == "done":
        return
    row._state = "busy"
    kind = row._src[0]
    body = row._src[-1]
    params = row._src[2] if kind == "func" else ()
    # every definition this row refers to must be resolved first
    for name in sorted(_deps(body, params)):
        dep = defs.get(name)
        if dep is None:
            continue
        if dep._state == "busy":
            return _fail(row, "circular definition")
        _resolve(dep, defs)
        if dep.kind == "error":
            return _fail(row, "circular definition" if dep.error == "circular definition"
                         else f"'{name}' is invalid")
    local = dict(BUILTINS)
    for name, d in defs.items():
        if d is not row and d._state == "done" and d.kind != "error":
            local[name] = sp.Symbol(name) if d.base else d.expr
    for p in params:
        local[p] = sp.Symbol(p)
    try:
        _build(row, kind, params, body, local, defs)
        row._state = "done"
    except ParseError as ex:
        _fail(row, str(ex), row.undefined)
    except Exception as ex:  # never let one row break the others
        _fail(row, _short(ex))


def _check(expr, defs, allowed_x=False, bound=()):
    """Validate a sympy expression. Returns (slider vars used, undefined single letters)."""
    if not isinstance(expr, sp.Expr):
        raise ParseError("not a number or expression")
    if expr.atoms(AppliedUndef):
        raise ParseError("unknown function")
    if expr.has(sp.zoo, sp.oo, -sp.oo, sp.nan):
        raise ParseError("undefined (division by zero?)")
    used, undefined = [], []
    for s in expr.free_symbols:
        n = s.name
        if n in bound:
            continue
        if n == "x":
            if not allowed_x:
                raise ParseError("x can't be used here")
        elif n == "y":
            raise ParseError("x = f(y) not supported" if not allowed_x else "y can't be used here (write y = ...)")
        elif len(n) != 1:
            raise ParseError(f"unknown name '{n}'")
        elif n in defs and defs[n].base:
            used.append(n)
        else:
            undefined.append(n)
    return tuple(sorted(used)), tuple(sorted(undefined))


def _need_defined(row: Row, undefined: tuple):
    if undefined:
        row.undefined = undefined
        raise ParseError("undefined: " + ", ".join(undefined))


def _reject_unapplied(result, defs) -> None:
    """A user function written without arguments (bare 'f', 'f + 1', ...) is a Lambda object, not a
    number or expression. Reject it with a helpful message."""
    items = []

    def walk(v):
        if isinstance(v, tuple):
            for e in v:
                walk(e)
        else:
            items.append(v)

    walk(result)
    found = []
    for e in items:
        if isinstance(e, sp.Basic):
            found += list(e.atoms(sp.Lambda))
    if not found:
        return
    names = sorted({n for n, d in defs.items()
                    if d.kind == "func" and d.expr is not None and any(f == d.expr for f in found)})
    if names:
        n = names[0]
        raise ParseError(f"'{n}' needs an argument, e.g. {n}(x)")
    raise ParseError("a function needs an argument, e.g. f(x)")


def _compile(args, expr):
    return sp.lambdify(args, expr, modules="numpy")


def _build(row: Row, kind: str, params: tuple, body: str, local: dict, defs: dict) -> None:
    result = _parse(body, local)
    _reject_unapplied(result, defs)

    if kind == "func":
        _, undef = _check(result, defs, bound=params)
        _need_defined(row, undef)
        row.expr = sp.Lambda(tuple(sp.Symbol(p) for p in params), result)
        return

    if isinstance(result, tuple):                       # points: (1, 2) or (1, 2), (3, 4)
        if kind != "expr":
            raise ParseError("a point can only be written on its own row")
        pts = _points(result)
        used, undef = set(), set()
        for pt in pts:
            for c in pt:
                u, d = _check(c, defs)
                used.update(u)
                undef.update(d)
        _need_defined(row, tuple(sorted(undef)))
        row.kind, row.expr, row.params = "points", pts, tuple(sorted(used))
        row.fn = [(_compile(row.params, a), _compile(row.params, b)) for a, b in pts]
        return

    if kind == "vline":                                 # 'x = ...' vertical line
        if isinstance(result, tuple):
            raise ParseError("x = ... needs a single value")
        try:
            used, undef = _check(result, defs)
        except ParseError as ex:
            if "x can't be used here" in str(ex):
                raise ParseError("x = ... can't depend on x") from None
            raise
        _need_defined(row, undef)
        row.kind, row.expr, row.params = "vline", result, used
        row.fn = _compile(used, result)
        return

    if kind == "var":
        used, undef = _check(result, defs)
        _need_defined(row, undef)
        row.expr, row.params = result, used
        if used:                                         # derived: b = 2a
            row.fn = _compile(used, result)
        else:                                            # plain number: gets a slider
            v = complex(result.evalf())
            if v.imag != 0:
                raise ParseError("not a real number")
            row.base, row.value = True, v.real
        return

    used, undef = _check(result, defs, allowed_x=True)  # 'y = ...' curve, bare curve, or calc
    _need_defined(row, undef)
    row.kind = "curve" if (kind == "curve" or X in result.free_symbols) else "calc"
    row.expr, row.params = result, used
    row.fn = _compile((X,) + used, result) if row.kind == "curve" else _compile(used, result)


def _points(result: tuple) -> list[tuple]:
    if len(result) == 2 and not any(isinstance(c, tuple) for c in result):
        pts = [result]
    elif result and all(isinstance(p, tuple) and len(p) == 2 for p in result):
        pts = list(result)
    else:
        raise ParseError("a point looks like (1, 2)")
    for pt in pts:
        if any(isinstance(c, tuple) or not isinstance(c, sp.Expr) for c in pt):
            raise ParseError("a point looks like (1, 2)")
    return [(p[0], p[1]) for p in pts]


# --------------------------------------------------------------------------
# numeric evaluation
# --------------------------------------------------------------------------

def slider_values(rows: list[Row]) -> dict[str, float]:
    return {r.name: r.value for r in rows if r.base and r.kind == "var"}


def _args(row: Row, values: dict[str, float]):
    return [np.float64(values[p]) for p in row.params]


def eval_scalar(row: Row, values: dict[str, float]) -> float:
    """Value of a calc row, derived variable or vertical line (may be nan/inf; ValueError if not real)."""
    with np.errstate(all="ignore"):
        v = complex(row.fn(*_args(row, values)))
    if v.imag != 0:
        raise ValueError("not a real number")
    return v.real


def format_number(v: float) -> str:
    return "undefined" if not np.isfinite(v) else f"{v:.10g}"


def eval_points(row: Row, values: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
    """Coordinates of a points row; points that aren't finite real numbers are dropped."""
    args = _args(row, values)
    xs, ys = [], []
    with np.errstate(all="ignore"):
        for fx, fy in row.fn:
            try:
                a, b = complex(fx(*args)), complex(fy(*args))
            except (TypeError, ValueError, ZeroDivisionError):
                continue
            if a.imag == 0 and b.imag == 0 and np.isfinite(a.real) and np.isfinite(b.real):
                xs.append(a.real)
                ys.append(b.real)
    return np.array(xs, dtype=float), np.array(ys, dtype=float)


def break_jumps(xs: np.ndarray, ys: np.ndarray, view_h: float) -> tuple[np.ndarray, np.ndarray]:
    """Insert NaN where the curve jumps across the whole view height with a sign flip
    (asymptotes of tan(x), 1/x ...), and turn inf into NaN. Plot with connect='finite'."""
    ys = np.where(np.isfinite(ys), ys, np.nan)
    if len(ys) < 2:
        return xs, ys
    a, b = ys[:-1], ys[1:]
    with np.errstate(invalid="ignore"):
        jump = (np.abs(b - a) > view_h) & (np.sign(a) != np.sign(b))
    idx = np.nonzero(jump)[0]
    return np.insert(xs, idx + 1, xs[idx]), np.insert(ys, idx + 1, np.nan)


def sample_curve(row: Row, values: dict[str, float], x0: float, x1: float, n: int,
                 y0: float, y1: float) -> tuple[np.ndarray, np.ndarray]:
    """Sample a curve row over [x0, x1] with n points, for the visible y range [y0, y1]."""
    xs = np.linspace(x0, x1, max(int(n), 2))
    with np.errstate(all="ignore"):
        ys = row.fn(xs, *_args(row, values))
        if np.iscomplexobj(ys):
            ys = np.where(np.imag(ys) == 0, np.real(ys), np.nan)
        ys = np.asarray(ys, dtype=float)
    if ys.shape != xs.shape:                       # constant expression such as y = 3
        ys = np.full(xs.shape, float(ys))
    h = abs(y1 - y0) or 1.0
    xs, ys = break_jumps(xs, ys, h)
    lo, hi = min(y0, y1) - 20 * h, max(y0, y1) + 20 * h   # keep Qt away from huge coordinates
    return xs, np.clip(ys, lo, hi)


def nearest_hit(cands, x: float, y: float, sx: float, sy: float, radius: float = 14.0):
    """Closest drawn curve/point to the mouse position (x, y), in data units.

    cands: iterable of (key, xs, ys); sx, sy: data units per pixel.
    Returns (key, hit_x, hit_y) if within radius pixels, else None. It measures
    distance to line segments so steep curves snap well; a 1-element array is a point.
    """
    best = None
    for key, xs, ys in cands:
        px, py = (np.asarray(xs) - x) / sx, (np.asarray(ys) - y) / sy
        if len(px) == 0:
            continue
        if len(px) == 1:
            cx, cy = px, py
        else:
            ax, ay, bx, by = px[:-1], py[:-1], px[1:], py[1:]
            dx, dy = bx - ax, by - ay
            length = dx * dx + dy * dy
            with np.errstate(all="ignore"):
                t = np.where(length > 0, -(ax * dx + ay * dy) / length, 0.0)
            t = np.clip(t, 0.0, 1.0)
            cx, cy = ax + t * dx, ay + t * dy
        with np.errstate(all="ignore"):
            d = np.hypot(cx, cy)
        d = np.where(np.isfinite(d), d, np.inf)
        i = int(np.argmin(d))
        if d[i] <= radius and (best is None or d[i] < best[0]):
            best = (float(d[i]), key, x + float(cx[i]) * sx, y + float(cy[i]) * sy)
    return None if best is None else best[1:]
