"""Warnings about habits in part files that make small edits go wrong.

    python -m lint parts/lid.py parts/box.py model.py

panda.part()/parts() run it on part files that rebuilt and print `[lint]` lines;
it never stops a build. It reads the code only (no geometry).

Rules:
  fragile-selection   edges or faces picked by position, bounding box or sort order:
                      a dimension change silently picks different ones
  magic-number        a dimension written as a number instead of a parameter
  stale-comment       a comment holding mm values or arithmetic, which goes stale
  long-function       build() or a feature too long to edit with confidence
  repeated-expression the same sum of parameters worked out in two files
  import-style        `import params` (the cache can't tell which values a part uses)
"""
import ast
import io
import os
import re
import sys
import tokenize

ALLOWED = {0, 1, 2, 3, 4, 0.5, 0.25, 45, 90, 180, 270, 360}
NAMED_ARGS = {"tol", "tolerance", "steps", "n", "count", "digits", "samples", "resolution", "angular_tolerance", "min_radius", "decimals", "align"}
MAX_PER_RULE = {"magic-number": 6, "stale-comment": 3}
LONG_FEATURE = 60
LONG_FILE = 80
PARAM = re.compile(r"^[A-Z][A-Z0-9_]*$")


RULES = {
    "fragile-selection": "picks edges/faces by position, bounding box or order, which breaks when a size changes; "
                         "use panda.edges_between(shape, \"a\", \"b\"), edges_of / faces_of, new_edges or edges_near",
    "magic-number": "dimensions written as numbers; name them in params.py or work them out from parameters",
    "stale-comment": "comments with values or arithmetic go stale when a parameter changes; say why, name the parameter",
    "long-function": "too long to edit with confidence; split build() into @panda.feature steps run by panda.chain(...) "
                     "and check the split with [changes] (it must say no geometry change)",
    "repeated-expression": "the same value is worked out in several files; define it once in params.py (an expression) and import it",
    "import-style": "use from params import NAME: the cache and the Parameters panel track which values each part uses",
}


def _finding(path, line, rule, message, detail=""):
    return {"file": path, "line": line, "rule": rule, "message": message, "detail": detail}


def _parents(tree):
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            child._parent = node


def _call_name(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None


def _is_feature(node):
    return any((isinstance(d, ast.Attribute) and d.attr == "feature") or (isinstance(d, ast.Name) and d.id == "feature") for d in node.decorator_list)


def _iterates_topology(comp):
    for gen in comp.generators:
        it = gen.iter
        while isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute):
            if it.func.attr in ("edges", "faces", "vertices", "wires"):
                return True
            it = it.func.value
    return False


def _fragile(path, tree):
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) == "filter_by_position":
            out.append(_finding(path, node.lineno, "fragile-selection", "", "filter_by_position"))
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Call) and _call_name(node.value) in ("sort_by", "group_by"):
            out.append(_finding(path, node.lineno, "fragile-selection", "", f"{_call_name(node.value)}()[i]"))
        elif isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)) and _iterates_topology(node):
            conds = [n for gen in node.generators for c in gen.ifs for n in ast.walk(c)]
            if any(isinstance(n, ast.Attribute) and n.attr in ("bounding_box", "center", "position_at", "X", "Y", "Z") for n in conds):
                out.append(_finding(path, node.lineno, "fragile-selection", "", "coordinate filter"))
    return out


def _skip_number(node):
    p = getattr(node, "_parent", None)
    while isinstance(p, (ast.UnaryOp, ast.Tuple, ast.List)):
        p = getattr(p, "_parent", None)
    if isinstance(p, ast.Call) and _call_name(p) in ("range", "round", "print", "enumerate", "zip", "Align", "Rot", "Vector", "Axis", "Location"):
        return True
    if isinstance(p, ast.keyword) and p.arg in NAMED_ARGS:
        return True
    if isinstance(p, (ast.Subscript, ast.Slice)):
        return True
    if isinstance(p, ast.BinOp) and isinstance(p.op, ast.Pow):
        return True
    if isinstance(p, ast.arguments):  # default argument values
        return True
    if isinstance(p, ast.Compare):  # thresholds in tests (if n > 3)
        return True
    if isinstance(p, (ast.JoinedStr, ast.FormattedValue)):
        return True
    return False


def _in_fragile_call(node):
    p = getattr(node, "_parent", None)
    while p is not None:
        if isinstance(p, ast.Call) and _call_name(p) == "filter_by_position":
            return True
        p = getattr(p, "_parent", None)
    return False


def _magic(path, tree):
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool)):
            continue
        v = abs(node.value)
        if v in ALLOWED or v <= 0.1 or (v >= 100 and v % 100 == 0) or _skip_number(node) or _in_fragile_call(node):
            continue
        out.append(_finding(path, node.lineno, "magic-number", "", str(node.value)))
    return out


COMMENT_NUM = re.compile(r"\d+(\.\d+)?\s*(mm|deg|°)\b|\d+(\.\d+)?\s*[-+*/=]\s*\d+(\.\d+)?")


def _comments(path, text):
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT and COMMENT_NUM.search(tok.string):
                out.append(_finding(path, tok.start[0], "stale-comment", ""))
    except (tokenize.TokenError, IndentationError):
        pass
    return out


def _long(path, tree, text, is_part):
    out = []
    has_features = False
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            feat = _is_feature(node)
            has_features |= feat
            if (feat or node.name == "build") and length > LONG_FEATURE:
                what = f"feature {node.name}" if feat else "build()"
                out.append(_finding(path, node.lineno, "long-function", "", f"{what} {length} lines"))
    lines = len(text.splitlines())
    if is_part and lines > LONG_FILE and not has_features:
        out = [f for f in out if "build()" not in f["detail"]]
        out.append(_finding(path, 1, "long-function", "", f"{lines} lines, no features"))
    return out


def _imports(path, tree):
    return [_finding(path, n.lineno, "import-style", "", "import params")
            for n in ast.walk(tree) if isinstance(n, ast.Import) and any(a.name == "params" for a in n.names)]


def _strip(node):
    """A comparable form of an expression: no positions, a + b same as b + a."""
    if isinstance(node, ast.BinOp):
        a, b = _strip(node.left), _strip(node.right)
        op = type(node.op).__name__
        if op in ("Add", "Mult"):
            a, b = sorted((a, b))
        return f"({a} {op} {b})"
    if isinstance(node, ast.UnaryOp):
        return f"({type(node.op).__name__} {_strip(node.operand)})"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant):
        return repr(node.value)
    return ast.dump(node, annotate_fields=False, include_attributes=False)


def _param_exprs(tree):
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp):
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            params = {n for n in names if PARAM.match(n)}
            ops = sum(isinstance(n, ast.BinOp) for n in ast.walk(node))
            if len(params) >= 2 and names == params and ops >= 2:
                out.append((node, _strip(node), ops))
    return out


def _repeated(files):
    seen = {}
    for path, tree in files:
        for node, key, ops in _param_exprs(tree):
            seen.setdefault(key, []).append((path, node.lineno, ops, ast.unparse(node)))
    out, reported = [], []
    for key, uses in sorted(seen.items(), key=lambda kv: -kv[1][0][2]):
        if len({u[0] for u in uses}) < 2 or any(key in r for r in reported):
            continue
        reported.append(key)
        where = ", ".join(f"{p}:{line}" for p, line, _o, _s in uses)
        out.append(_finding(uses[0][0], uses[0][1], "repeated-expression", "", f"{uses[0][3]} in {where}", ))
        out[-1]["files"] = sorted({u[0] for u in uses})
    return out


def lint_files(paths, others=()):
    """Findings for paths. others are files only compared against (repeated expressions)."""
    findings, trees = [], []
    for path in list(paths) + [p for p in others if p not in paths]:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            tree = ast.parse(text)
        except (OSError, SyntaxError, ValueError):
            continue
        trees.append((path, tree))
        if path not in paths or os.path.basename(path) == "params.py":
            continue
        _parents(tree)
        is_part = os.path.basename(os.path.dirname(os.path.abspath(path))) == "parts" and not os.path.basename(path).startswith("_")
        found = _fragile(path, tree) + _imports(path, tree) + _long(path, tree, text, is_part)
        if is_part:
            found += _magic(path, tree) + _comments(path, text)
        findings += _limit(found)
    findings += [f for f in _repeated(trees) if set(f.get("files", [f["file"]])) & set(paths)]
    return sorted(findings, key=lambda f: (f["file"], f["line"]))


def _limit(found):
    """One finding per rule and line; the noisy rules capped per file."""
    out, counts, seen = [], {}, set()
    for f in sorted(found, key=lambda f: f["line"]):
        if (f["rule"], f["line"], f["detail"]) in seen:
            continue
        seen.add((f["rule"], f["line"], f["detail"]))
        counts[f["rule"]] = counts.get(f["rule"], 0) + 1
        cap = MAX_PER_RULE.get(f["rule"])
        if cap and counts[f["rule"]] > cap:
            continue
        out.append(f)
    for rule, n in counts.items():
        cap = MAX_PER_RULE.get(rule)
        if cap and n > cap:
            [f for f in out if f["rule"] == rule][-1]["more"] = n - cap
    return out


def format_lines(findings):
    """One line per rule: what is wrong and how to fix it, then where."""
    lines = []
    for rule, why in RULES.items():
        hits = [f for f in findings if f["rule"] == rule]
        if not hits:
            continue
        where, by_file = [], {}
        for f in hits:
            by_file.setdefault(f["file"], []).append(f)
        for path, fs in by_file.items():
            bits = []
            for f in fs:
                bit = str(f["line"]) + (f" ({f['detail']})" if f["detail"] and rule != "fragile-selection" else "")
                bits.append(bit + (f" +{f['more']} more" if f.get("more") else ""))
            where.append(f"{path}:{', '.join(bits)}")
        lines.append(f"[lint] {rule}: {why}. At {'; '.join(where)}")
    return lines


if __name__ == "__main__":
    print("\n".join(format_lines(lint_files(sys.argv[1:]))) or "[lint] clean")
