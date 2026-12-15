"""Bounded feedback search over real model.py parameters. Run from the project root."""
from contextlib import chdir
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4
import json
import os
from itertools import product
import numpy as np
import simulation as sim


def save(path,data):
    sim.atomic(path,json.dumps(data,allow_nan=False,indent=2).encode())


def parameters(source, values):
    for key, value in values.items():
        if key.startswith("print."):
            continue  # print settings live in the study, not model.py
        if not re.fullmatch("[A-Z][A-Z0-9_]*",key):
            raise ValueError("Select numeric model parameters.")
        pattern = rf"^({key}[ \t]*=[ \t]*)-?(?:\d+\.?\d*|\.\d+)(?=[ \t]*(?:#.*)?$)"
        source,count = re.subn(pattern, lambda match: match[1]+str(value), source, flags=re.M)
        if count != 1:
            raise ValueError(f"Expected one assignment to {key}.")
    return source


def _forked(folder, timeout=90):
    """Run model.py in a fork of this process: build123d stays imported, saving ~1 s per candidate."""
    import build123d  # noqa: F401  warm the CAD kernel once, before forking
    import select
    import signal
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:  # child
        code = 1
        try:
            os.close(read)
            import runpy, traceback
            os.chdir(folder)
            sys.path.insert(0, str(folder))
            sys.argv = ["model.py"]
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 1)
            try:
                runpy.run_path("model.py", run_name="__main__")
                code = 0
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
                if code:
                    os.write(write, str(e.code).encode()[-2000:])
            except BaseException:
                os.write(write, traceback.format_exc().encode(errors="replace")[-2000:])
        finally:
            os._exit(code)
    os.close(write)
    message = b""
    ready, _, _ = select.select([read], [], [], timeout)
    if not ready:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        os.close(read)
        raise subprocess.TimeoutExpired("model.py", timeout)
    while chunk := os.read(read, 4096):
        message += chunk
    os.close(read)
    _, status = os.waitpid(pid, 0)
    if os.waitstatus_to_exitcode(status):
        raise ValueError(message.decode(errors="replace")[-350:] or "model.py failed")


def build(root, folder, source):
    for name in ("refs","assets"):
        if (root/name).is_dir():
            shutil.copytree(root/name,folder/name)
    for p in root.glob("*.py"):
        if p.name not in ("model.py","simulate.py"):
            shutil.copyfile(p,folder/p.name)
    (folder/"model.py").write_text(source,encoding="utf-8")
    if hasattr(os, "fork"):
        _forked(folder)
    else:
        env = dict(os.environ,PYTHONPATH=str(Path(sim.__file__).parent.resolve()),PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run([sys.executable,"model.py"],cwd=folder,env=env,capture_output=True,timeout=90)
        if proc.returncode:
            raise ValueError(proc.stderr.decode(errors="replace")[-350:])
    path = folder/"out/requirements.json"
    if path.exists():
        failed = [r["name"] for r in json.loads(path.read_bytes()) if not r["passed"]]
        if failed:
            raise ValueError("CAD requirements failed: "+", ".join(failed))


def optimize(part, choices, setup, *, minimum_ratio, maximum_mm, max_g=None, max_cost=None,
             cost=None, budget=12, tolerance=5, apply=False):
    """setup(info, params) returns a static study. cost(params,mass_g) returns full estimated cost."""
    root = Path.cwd()
    source = (root/"model.py").read_bytes()
    original = sim.fingerprint(part)
    minimum_ratio = sim.number(minimum_ratio,"minimum ratio",1)
    maximum_mm = sim.number(maximum_mm,"maximum mm",1e-10)
    if max_cost is not None and cost is None:
        raise ValueError("Supply a cost model including applicable material and process costs.")
    if max_cost is not None: max_cost=sim.number(max_cost,"maximum cost",1e-10)
    if max_g is not None: max_g=sim.number(max_g,"maximum mass",1e-10)
    budget=int(sim.number(budget,"iteration budget",1,100))
    if not choices or any(not values for values in choices.values()):
        raise ValueError("Provide a finite list of values for each model parameter.")
    grid = []
    count=1
    choices=dict(choices)
    for name, values in choices.items():
        if isinstance(values, dict):
            # Continuous range sampled at a manufacturing step, e.g. dict(min=2, max=6, step=0.4).
            lo,hi,st=(sim.number(values[k],name) for k in ("min","max","step"))
            if st<=0 or hi<lo: raise ValueError(f"Check the range for {name}.")
            values=choices[name]=[round(lo+i*st,10) for i in range(int(np.floor((hi-lo)/st+1e-9))+1)]
        if name.startswith("print.") and name[6:] not in ("infill","walls","skins","pattern","build","layer"):
            raise ValueError("Print variables are print.infill, print.walls, print.skins, print.layer, print.pattern or print.build.")
        if name in ("print.pattern","print.build"):
            grid.append(list(dict.fromkeys(values)))
            count*=len(grid[-1])
            continue
        for v in values:
            sim.number(v,name)
            if type(v) not in (int,float): raise ValueError("Use numerical parameter values.")
        grid.append(sorted(set(values)))
        count *= len(grid[-1])
        if count>10000: raise ValueError("Narrow the design grid.")
    parameters(source.decode(),dict(zip(choices,[r[0] for r in grid])))
    options = list(product(*grid))
    bounds = [(0,len(r)-1) for r in grid]
    folder=root/"simulation/designs"/uuid4().hex
    folder.mkdir(parents=True)
    (folder/"original.py").write_bytes(source)
    rows=[]
    best=None
    load_signature=None
    search=dict(folder=str(folder.relative_to(root)),cases=rows,selectedIndex=None,applied=False,
                limits=dict(minimumRatio=minimum_ratio,maximumMM=maximum_mm,maxG=max_g,maxCost=max_cost,tolerance=tolerance))
    def record():
        save(folder/"search.json",search)
        save(root/"simulation/search.json",search)
    # Explore the middle first, then move towards the lightest feasible boundary.
    # Use nearest solved points for estimated constraint violation and mass.
    def coords(p):
        # Normalized index position works for numbers and for categories such as pattern.
        return [r.index(v)/(hi or 1) for v,r,(_,hi) in zip(p,grid,bounds)]
    solved=[]
    def score(p):
        x=coords(p)
        if not solved:
            return sum((v-.5)**2 for v in x)
        close=sorted((sum((a-b)**2 for a,b in zip(x,y)),penalty,mass) for y,penalty,mass in solved)
        if len(rows)%4==3: return -close[0][0]
        neighbors=close[:4]
        weights=[1/max(d,1e-10) for d,_,_ in neighbors]
        scale=max(m for _,_,m in solved)
        return sum(w*(4*err+m/scale) for w,(_,err,m) in zip(weights,neighbors))/sum(weights)-.15*close[0][0]
    for i in range(min(budget,count)):
        point=min(options,key=score)
        options.remove(point)
        params=dict(zip(choices,point))
        row=dict(parameters=params,eligible=False)
        rows.append(row)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            trial=Path(tmp)
            try:
                code=parameters(source.decode(),params)
                build(root,trial,code)
                with chdir(trial):
                    info=sim.inspect_part(part)
                    study=dict(setup(info,dict(params)),part=part,revision=info["revision"],type="Static",
                               verify=True,order=2,tolerance=tolerance)
                    printed={k[6:]:v for k,v in params.items() if k.startswith("print.")}
                    if printed:
                        study["print"]=dict(study.get("print") or dict(build="auto"),**printed)
                    signature=[{k:v for k,v in c.items() if k not in ("face","other")} for c in study["conditions"]]
                    if load_signature is None: load_signature=signature
                    if signature!=load_signature: raise ValueError("Load or support definitions changed.")
                    result=sim.run(study)
                    metrics=result["metrics"]
                    checks=result["checks"]
                    mass=metrics["Mass g"]
                    price=sim.number(cost(params,mass),"estimated cost",0) if cost else None
                    ratio=metrics["Min strength ratio"]
                    if checks.get("singularAtSupport"): ratio=checks["ratioAway"]  # judged away from ideal supports
                    travel=metrics["Displacement mm"]
                    limits={"strength":minimum_ratio/ratio,"deflection":travel/maximum_mm}
                    if max_g is not None: limits["mass"]=mass/max_g
                    if max_cost is not None: limits["cost"]=price/max_cost
                    reasons=[k for k,v in limits.items() if v>1]
                    if checks.get("warning") or checks["poor"]: reasons.append("mesh")
                    row.update(mass=mass,cost=price,ratio=ratio,travel=travel,eligible=not reasons,
                               rejected=reasons,revision=study["revision"],notes=result["notes"])
                    solved.append((coords(point),sum(max(0,v-1) for v in limits.values())+int("mesh" in reasons),mass))
                    if not reasons and (best is None or mass<best[0]):
                        best=(mass,study,code)
                        search["selectedIndex"]=i
                        sim.atomic(folder/"candidate.py",code.encode())
                        sim.atomic(folder/"candidate.step",sim.part_file(part).read_bytes())
                        sim.atomic(folder/"result.json",Path("simulation/result.json").read_bytes())
            except (ValueError,RuntimeError,subprocess.TimeoutExpired,KeyError) as err:
                row["error"]=str(err)[:400]
        record()
    if best is None: return search
    # Rebuild from scratch and repeat the exact selected case before export or application.
    _,study,code=best
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage=Path(tmp)
        build(root,stage,code)
        with chdir(stage):
            repeat=sim.run(study)
            for key,v in repeat["metrics"].items():
                first=json.loads((folder/"result.json").read_bytes())["metrics"][key]
                if abs(first-v)>1e-6*max(1,abs(first)):
                    raise ValueError("Selected solve was not reproducible. Original model retained.")
            if repeat["checks"].get("warning") or repeat["checks"]["poor"]:
                raise ValueError("Selected mesh did not pass verification on rebuild.")
            shutil.copyfile(sim.report(),folder/"report.pdf")
        search["repeated"]=True
        if apply:
            if (root/"model.py").read_bytes()!=source or sim.fingerprint(part)!=original:
                raise ValueError("The original model changed during optimization. Re-run the search.")
            backup=folder/"original-out"
            (root/"out").rename(backup)
            try:
                (stage/"out").rename(root/"out")
                sim.atomic(root/"model.py",code.encode())
                sim.run(dict(study,designSearch=dict(selected=search["selectedIndex"],cases=len(rows),
                         parameters=rows[search["selectedIndex"]]["parameters"],limits=search["limits"])))
                search["applied"]=True
            except Exception:
                if (root/"out").exists(): (root/"out").rename(stage/"out")
                backup.rename(root/"out")
                sim.atomic(root/"model.py",source)
                raise
        record()
    return search
