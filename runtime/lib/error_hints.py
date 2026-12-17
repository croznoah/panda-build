"""One line of help under a traceback, for mistakes whose fix is known.

The agent reads a command's output and pays for another round trip to look up what
it needs: a function's arguments, the module a name lives in, what to use instead of
a fillet that does not fit. sitecustomize.py prints it with the error instead.
"""
import inspect
import os
import re
import sys
import types

LIB = os.path.dirname(os.path.abspath(__file__))
FITTING = "panda.{0}(part, edges, size) steps down to the largest size that fits instead of failing"


def _panda_modules():
    return {f[:-3] for f in os.listdir(LIB) if f.endswith(".py")}


def _home(name):
    """The Panda modules that define name, found without importing them."""
    found = []
    for module in sorted(_panda_modules()):
        with open(os.path.join(LIB, module + ".py"), encoding="utf8") as f:
            if re.search(rf"^(?:def|class) {re.escape(name)}\b|^{re.escape(name)} = ", f.read(), re.M):
                found.append(module)
    return found


def _called(qualname, frame):
    """The function or class a TypeError names, looked up where the call was made."""
    scope = {**frame.f_globals, **frame.f_locals}
    modules = [v for v in scope.values() if isinstance(v, types.ModuleType)]
    first, *rest = qualname.split(".")
    for holder in [scope, *(vars(m) for m in modules), *(vars(sys.modules[m]) for m in ("panda", "build123d") if m in sys.modules)]:
        target = holder.get(first)
        for part in rest:
            target = getattr(target, part, None)
        if callable(target) and getattr(target, "__qualname__", None) == qualname:
            return target
    for value in frame.f_locals.values():  # a method of an object at hand
        target = getattr(type(value), rest[-1], None) if rest else None
        if callable(target) and getattr(target, "__qualname__", None) == qualname:
            return target
    return None


def _usage(target, name):
    signature = re.sub(r"\b(?:[a-z_]\w*\.)+(?=[A-Z])", "", str(inspect.signature(target)))
    signature = re.sub(r"<([\w.]+)(?:: [^>]*)?>", r"\1", re.sub(r"(: |-> )'([^']*)'", r"\1\2", signature)).replace("(self, ", "(")
    doc = (inspect.getdoc(target) or "").split("\n\n")[0].replace("\n", " ")
    return f"{name}{signature}" + (f": {doc[:200]}" if doc else "")


def hint(error, trace):
    text = str(error)
    while trace and trace.tb_next:
        trace = trace.tb_next
    frame = trace.tb_frame if trace else None

    call = re.match(r"([\w.]+)\(\) (?:got|takes|missing)", text)
    if isinstance(error, TypeError) and call and frame:
        target = _called(call[1], frame)
        return target and _usage(target, call[1].removesuffix(".__init__"))
    if re.match(r"(?:Failed creating a|Fillet algorithm failed)", text):
        kind = "chamfer" if "chamfer" in text else "fillet"
        if "Vertex" in text:
            return "The corner's two sides are too short for that radius: use less than half of the shorter one, or fillet the solid's edges with panda.fillet, which steps down to what fits."
        return FITTING.format(kind) + "."
    if text.startswith(("Nothing to fillet", "Nothing to chamfer", "objects must be provided")):
        return "The selection is empty. Select edges by what made them: panda.edges_between(shape, \"boss\", \"plate\"), panda.edges_of(shape, \"pocket\"), panda.new_edges(after, before) or panda.edges_near(part, (x, y, z))."
    missing = re.match(r"cannot import name '(\w+)' from '(\w+)'|module '(\w+)' has no attribute '(\w+)'|No module named '(?:panda\.)(\w+)'", text)
    if missing and isinstance(error, (ImportError, AttributeError)):
        name = missing[1] or missing[4] or missing[5]
        asked = missing[2] or missing[3] or "panda"
        if asked in _panda_modules():
            if name in _panda_modules():
                return f"{name} is a module of its own: import {name}."
            homes = [m for m in _home(name) if m != asked]
            return f"{name} is in {' and '.join(homes)}." if homes else None
    return None


def show(error, trace):
    line = hint(error, trace)
    if line:
        print("[hint] " + line, file=sys.stderr)
