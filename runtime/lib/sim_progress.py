"""Live progress for long simulation runs.

The app reads simulation/.progress.json while a command runs and shows it as a
progress card in the chat. Writes are throttled and never raise: progress must
not be able to break a solve.
"""

import json
import os
import time
from pathlib import Path

FILE = Path("simulation") / ".progress.json"
STAGES = ("Meshing", "Solving", "Saving")
_state = None
_written = 0.0
_finished = []


def _write(force=False):
    global _written
    now = time.time()
    if not force and now - _written < 0.25:
        return
    _written = now
    try:
        FILE.parent.mkdir(exist_ok=True)
        tmp = FILE.with_name(f".progress.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(dict(_state, updated=now, finished=_finished[-12:])))
        os.replace(tmp, FILE)
    except Exception:
        pass


def begin(study):
    """Start a run: one card row per sim.run call."""
    global _state
    _state = dict(
        pid=os.getpid(),
        title=str(study.get("title") or study.get("type") or "Study")[:80],
        type=study.get("type", ""),
        stage="Meshing",
        stages=list(STAGES),
        fraction=None,
        detail="",
        started=time.time(),
        stageStarted=time.time(),
        count=len(_finished) + 1,
    )
    _write(force=True)


def stage(name, fraction=None, detail=""):
    """Enter a stage (one of STAGES) or update its fraction (0..1) and detail."""
    if _state is None:
        return
    changed = name != _state["stage"]
    if changed:
        _state["stageStarted"] = time.time()
    _state.update(stage=name, fraction=None if fraction is None else max(0.0, min(1.0, float(fraction))), detail=str(detail)[:90])
    _write(force=changed)


def step(fraction, detail=""):
    """Update the fraction of the current stage."""
    if _state is not None:
        stage(_state["stage"], fraction, detail)


def end(ok=True, summary=""):
    global _state
    if _state is None:
        return
    _finished.append(dict(title=_state["title"], ok=bool(ok), seconds=round(time.time() - _state["started"], 1), summary=str(summary)[:60]))
    _state.update(stage="Done" if ok else "Failed", fraction=1.0 if ok else None, detail="")
    _write(force=True)
    _state = None
