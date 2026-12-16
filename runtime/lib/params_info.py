"""The design's parameters, for the app's parameters panel.

    python -m params_info            # JSON on stdout

Reads params.py (or, for a single-file design, the top-level constants of
model.py): every UPPER_CASE name with its value, unit, description, range and
section, whether it can be edited (a plain number) or is derived from others,
and which parts/<name>.py files it shapes (directly or through derived values).

Comment conventions, all optional:
    # == Arm ==                                   a section
    ARM_REACH = 88.0  # [mm] Reach from the wall (60..120)
    TEETH = 20  # [count] Gear teeth (8..80)
    ARM_LEN = ARM_REACH - PLATE_T                 derived: shown, not editable
"""
import ast
import io
import json
import math
import os
import re
import sys
import tokenize

NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
SECTION = re.compile(r"^#\s*(?:[=\-#*]{2,}\s*)?(.+?)\s*[=\-#*]*\s*$")
RANGE = re.compile(r"\(\s*(-?\d+(?:\.\d+)?)\s*(?:\.\.|–|—|to)\s*(-?\d+(?:\.\d+)?)\s*\)")
UNIT = re.compile(r"^\[([^\]]{1,12})\]\s*")


def _comments(source):
    """Comment text by line, and which lines hold only a comment."""
    trailing, alone = {}, {}
    code_lines = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                if tok.start[0] in code_lines:
                    trailing[tok.start[0]] = tok.string
                else:
                    alone[tok.start[0]] = tok.string
            elif tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER):
                for line in range(tok.start[0], tok.end[0] + 1):
                    code_lines.add(line)
    except (tokenize.TokenError, IndentationError):
        pass
    return trailing, alone


def _section_name(comment):
    text = comment.lstrip("#").strip()
    # Only rule-like comments (# == Arm ==, # --- Arm ---, ## Arm) start a section.
    if not re.match(r"^#{1,2}\s*[=\-#*]{2,}|^##\s", comment):
        return None
    m = SECTION.match("#" + text) if text else None
    name = (m.group(1) if m else text).strip(" =-#*")
    name = re.split(r"\s*[(:—]", name)[0].strip()
    return name[:40] or None


# Short forms CAD code uses for names, spelled out for labels. A one-letter word
# counts only at the end of a name ("BOX_W" is the box's width, "W_BOX" is unclear).
_WORDS = {
    "dia": "diameter", "diam": "diameter", "rad": "radius", "thk": "thickness", "thick": "thickness",
    "clr": "clearance", "clear": "clearance", "ht": "height", "hgt": "height", "len": "length", "wid": "width",
    "ang": "angle", "deg": "angle", "off": "offset", "ofs": "offset", "ext": "extension", "int": "inner",
    "od": "outer diameter", "id": "inner diameter", "defl": "deflection", "eps": "allowance", "tol": "tolerance",
    "num": "count", "qty": "count", "cnt": "count", "pos": "position", "ctr": "centre", "sp": "spacing",
    "dist": "distance", "max": "max", "min": "min", "mm": "", "rib": "rib", "fil": "fillet", "ch": "chamfer",
    "bot": "bottom", "btm": "bottom", "lt": "left", "rt": "right", "fr": "front", "bk": "back",
}
_LAST = {"w": "width", "h": "height", "d": "diameter", "r": "radius", "t": "thickness", "l": "length", "z": "Z", "n": "count", "a": "angle", "x": "X", "y": "Y"}
# Things that are round, so their D is a diameter rather than a depth.
_ROUND = {"pin", "hole", "bore", "shaft", "rod", "boss", "screw", "bolt", "magnet", "tube", "pipe", "wire", "ball", "wheel", "pulley",
          "spring", "axle", "knuckle", "pivot", "press", "dowel", "bearing", "nut", "insert", "thread", "post", "peg", "cyl", "cylinder",
          "barrel", "bushing", "gear", "disc", "disk", "cap", "head", "counterbore", "cbore", "csk", "outer", "inner", "o", "i"}
_FIRST = {"n": "number of", "x": "X", "y": "Y", "z": "Z"}


def _humanize(name):
    """BOX_W -> "Box width", N_RIBS -> "Number of ribs", PIN_PIVOT_D -> "Pin pivot diameter"."""
    words = [w for w in re.split(r"[_\s]+", name.strip("_").lower()) if w]
    if not words:
        return name
    out = []
    for i, w in enumerate(words):
        last, first = i == len(words) - 1, i == 0
        if w == "d" and not first:
            out.append("diameter" if words[i - 1] in _ROUND else "depth")
        elif len(w) == 1 and not first and w in _LAST:
            out.append(_LAST[w])
        elif len(w) == 1 and first and len(words) > 1 and w in _FIRST:
            out.append(_FIRST[w])
        elif w in _WORDS:
            if _WORDS[w]:
                out.append(_WORDS[w])
        else:
            out.append(w)
    text = " ".join(out) or " ".join(words)
    return text[0].upper() + text[1:]


def _describe(comment, name):
    text = comment.lstrip("#").strip() if comment else ""
    unit = None
    m = UNIT.match(text)
    if m:
        unit = m.group(1).strip()
        text = text[m.end():]
    lo = hi = None
    head = text
    r = RANGE.search(text)
    if r:
        lo, hi = float(r.group(1)), float(r.group(2))
        if lo > hi:
            lo, hi = hi, lo
        # "Rod diameter (6..12) drawing": the name is what comes before the range.
        head = text[: r.start()]
        text = (text[: r.start()] + text[r.end():]).strip()
    text = text.strip(" -—:;,")
    head = re.sub(r"\s*\(?\b(user|design|drawing|spec|standard|measured|est\.?|estimate[d]?|assumed|calc(ulated)?)\b\)?\s*$", "", head.strip(" -—:;,"), flags=re.I)
    label = re.split(r"\s*(?:;|—| - |\(|, )", head)[0].strip() if head else ""
    # A comment that restates the value ("2.2 mm bold ridge") is no name for it.
    if not label or len(label) > 44 or re.match(r"^[~≈+\-]?\d", label):
        label = _humanize(name)
    else:
        label = label[0].upper() + label[1:]
    guessed = unit is None
    if guessed:
        if re.search(r"ANGLE|_DEG$|_DEG_|TILT|TWIST", name):
            unit = "°"
        elif re.search(r"(^N_|_N$|COUNT|TEETH|NUM|STARTS|SIDES|SEGMENTS)", name):
            unit = ""
        elif re.search(r"RATIO|SCALE|FACTOR|_SF$|PERCENT", name):
            unit = ""
        else:
            unit = "mm"
    elif unit.lower() in ("deg", "degrees", "degree"):
        unit = "°"
    elif unit in ("-", "count", "#"):
        unit = ""
    return {"label": label, "description": text[:200], "unit": unit, "unit_guessed": guessed, "min": lo, "max": hi}


def _literal(node):
    """The number a plain literal assignment holds, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)) and isinstance(node.operand, ast.Constant):
        v = node.operand.value
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return -v if isinstance(node.op, ast.USub) else v
    return None


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}


def _char_col(line_text, byte_col):
    return len(line_text.encode("utf-8")[:byte_col].decode("utf-8", errors="ignore"))


def read(path, *, literals_only=False):
    with open(path, encoding="utf-8") as f:
        source = f.read()
    tree = ast.parse(source)
    lines = source.splitlines()
    trailing, alone = _comments(source)
    sections = sorted((line, name) for line, c in alone.items() if (name := _section_name(c)))
    whole = os.path.basename(path) == "params.py"
    env = {"math": math, "pi": math.pi, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
           "radians": math.radians, "degrees": math.degrees, "atan": math.atan, "atan2": math.atan2,
           "ceil": math.ceil, "floor": math.floor, "round": round, "min": min, "max": max, "abs": abs, "int": int, "float": float}
    if whole and not literals_only:
        # params.py is plain values: run it whole so every derived value is exact.
        try:
            exec(compile(source, path, "exec"), env)
        except Exception:
            pass
    out = []
    for node in tree.body:
        if not (isinstance(node, (ast.Assign, ast.AnnAssign))):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) != 1 or not isinstance(targets[0], ast.Name) or not NAME.match(targets[0].id):
            continue
        if node.value is None:
            continue
        name = targets[0].id
        value_node = node.value
        literal = _literal(value_node)
        if literals_only:
            if literal is None:
                continue
            env[name] = literal
        elif not whole:
            try:
                env[name] = eval(compile(ast.Expression(value_node), path, "eval"), env)
            except Exception:
                pass
        value = env.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue  # strings, tuples and shapes are not dimensions
        line = node.lineno
        text = lines[line - 1] if line <= len(lines) else ""
        section = next((s for l, s in reversed(sections) if l < line), None)
        entry = {
            "name": name,
            "value": value,
            "integer": isinstance(value, int),
            "editable": literal is not None and value_node.lineno == value_node.end_lineno,
            "expr": None if literal is not None else ast.get_source_segment(source, value_node),
            "refs": sorted(n for n in _names(value_node) if NAME.match(n)),
            "group": section,
            "line": line,
            "col": _char_col(text, value_node.col_offset),
            "end_col": _char_col(text, value_node.end_col_offset),
            **_describe(trailing.get(line), name),
        }
        out.append(entry)
    return out


def patch_source(source, overrides):
    """source with the plain values of top-level NAME = <number> lines replaced."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    edits = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in overrides and _literal(node.value) is not None and node.value.lineno == node.value.end_lineno:
                value = overrides[name]
                text = repr(int(round(value))) if isinstance(_literal(node.value), int) else repr(float(value))
                edits.append((node.value.lineno, node.value.col_offset, node.value.end_col_offset, text))
    for line, start, end, text in sorted(edits, reverse=True):
        raw = lines[line - 1].encode("utf-8")
        lines[line - 1] = (raw[:start] + text.encode() + raw[end:]).decode("utf-8")
    return "".join(lines)


def usage(params):
    """parts/<name>.py -> the parameters that shape it, following derived values."""
    known = {p["name"]: p for p in params}
    by_part = {}
    if not os.path.isdir("parts"):
        return by_part
    for file in sorted(os.listdir("parts")):
        if not file.endswith(".py") or file.startswith("_"):
            continue
        try:
            with open(os.path.join("parts", file), encoding="utf-8") as f:
                tree = ast.parse(f.read())
        except (SyntaxError, OSError):
            continue
        used, todo = set(), [n for n in _names(tree) if n in known]
        while todo:
            n = todo.pop()
            if n in used:
                continue
            used.add(n)
            todo += [r for r in known[n]["refs"] if r in known]
        by_part[file[:-3]] = sorted(used)
    return by_part


def main():
    path = "params.py" if os.path.isfile("params.py") else "model.py" if os.path.isfile("model.py") else None
    if path is None:
        print(json.dumps({"file": None, "params": [], "parts": {}}))
        return
    try:
        params = read(path, literals_only="--literals" in sys.argv)
    except SyntaxError as error:
        print(json.dumps({"file": path, "error": f"{path} line {error.lineno}: {error.msg}", "params": [], "parts": {}}))
        return
    print(json.dumps({"file": path, "params": params, "parts": usage(params) if path == "params.py" else {}}))


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    main()
