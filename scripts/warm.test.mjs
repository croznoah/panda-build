// The warm Python (runtime/lib/warm.py) against a normal start: the same commands must
// print the same and exit the same. Linux with bubblewrap only, as the feature is.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Sandbox } from "../src/main/sandbox.js";

const sandbox = new Sandbox({ runtimeDir: path.resolve("runtime") });
const skip = sandbox.mode !== "bwrap" || !sandbox.available() || os.freemem() < 4e9;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function project(t) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-warm-"));
    t.after(() => {
        sandbox.discard(dir);
        fs.rmSync(dir, { force: true, recursive: true });
    });
    return dir;
}

// Runs where a warm Python is ready, waiting for it first.
async function warm(dir, command, options = {}) {
    sandbox.prepare(dir);
    const spare = sandbox.spares.get(dir);
    assert.ok(spare, "a sandbox is waiting");
    // Its socket is listed in the sandbox's own network namespace once it is ready.
    const started = Date.now();
    while (!ready(spare.child.pid)) {
        assert.ok(Date.now() - started < 30000, "the warm Python became ready");
        await sleep(50);
    }
    return sandbox.run(dir, command, { onOutput: null, ...options });
}

function ready(pid) {
    const kids = (p) => {
        try {
            return fs.readFileSync(`/proc/${p}/task/${p}/children`, "utf8").trim().split(" ").filter(Boolean);
        } catch {
            return [];
        }
    };
    for (const all = [String(pid)]; all.length; ) {
        const p = all.pop();
        try {
            if (fs.readFileSync(`/proc/${p}/net/unix`, "utf8").includes("@panda-warm") && fs.readFileSync(`/proc/${p}/cmdline`, "utf8").includes("warm.py")) return true;
        } catch {}
        all.push(...kids(p));
    }
    return false;
}

const cold = (dir, command, options = {}) => sandbox.run(dir, command, { onOutput: null, warm: false, ...options });

const FILES = {
    "say.py": "import sys, os\nprint(__name__, __file__, sys.argv, sys.path, os.getcwd(), sys.orig_argv, sys.executable)\nprint(sorted(globals()), __spec__, __package__, __doc__, type(__loader__).__name__, __cached__)\n",
    "helper.py": "VALUE = 7\ndef fail():\n    raise ValueError('from helper')\n",
    "boom.py": "import helper\n\ndef outer():\n    try:\n        {}['x']\n    except KeyError as e:\n        helper.fail()\n\nprint('before')\nouter()\n",
    "syntax.py": "print('never')\nx = (1,\ndef f(:\n",
    "sub/inner.py": "import sys\nprint(sys.path[0], sys.argv, __file__)\n",
    "pkg/__init__.py": "",
    "pkg/__main__.py": "import sys\nprint('main of pkg', sys.argv, __package__, __spec__.name)\n",
    "pkg/mod.py": "import sys\nfrom . import __name__ as n\nprint(n, sys.argv, sys.path[0], __name__, __package__)\nif len(sys.argv) > 1: raise RuntimeError('mod')\n",
    "hooks.py": "import atexit, sys, threading, time\natexit.register(lambda: print('atexit'))\nold = sys.excepthook\ndef hook(t, v, tb):\n    print('hook', t.__name__, tb.tb_frame.f_code.co_filename, tb.tb_lineno)\n    old(t, v, tb)\nsys.excepthook = hook\nthreading.Thread(target=lambda: (time.sleep(0.2), print('thread done'))).start()\nraise RuntimeError('end')\n",
    "model.py": "from build123d import *\nimport panda\npart = Box(20, 12, 8).fillet(2, Box(20, 12, 8).edges().filter_by(Axis.Z)) if False else Box(20, 12, 8) + Pos(0, 0, 6) * Cylinder(3, 8)\npanda.export(part, 'block')\n",
    "stack.py": "import traceback, inspect\ndef f():\n    return [x.name for x in traceback.extract_stack()][-2:]\nprint(f())\n",
    "pick.py": "import pickle, sys\nclass A:\n    def __init__(self): self.v = 3\nprint(pickle.loads(pickle.dumps(A())).v, A.__module__, A)\n",
    "pool.py": "from concurrent.futures import ProcessPoolExecutor\ndef sq(x): return x * x\nif __name__ == '__main__':\n    with ProcessPoolExecutor(2) as p: print(list(p.map(sq, range(5))))\n",
};

const COMMANDS = [
    "python say.py a 'b c' --flag -c",
    "python3 -W ignore say.py",
    "python ./say.py; python sub/../say.py; python /work/say.py",
    "cd sub && python inner.py x; python ../say.py",
    "python -c 'import sys; print(sys.argv, sys.path, __name__, sorted(globals()), sys.orig_argv)' one two",
    "python - x y <<'EOF'\nimport sys\nprint(sys.argv, sys.path, sorted(globals()), repr(sys.stdin.read()))\nEOF",
    "python <<'EOF'\nimport sys\nprint(sys.argv, repr(sys.stdin.read()))\nraise KeyError('in stdin')\nEOF",
    "printf 'one\\ntwo\\n' | python -c 'import sys; print([l for l in sys.stdin], sys.stdin.name, sys.stdout.name, sys.stdin.encoding, sys.stdout.errors)'",
    "python -c 'import sys; print(sys.stdin.readline()); print(repr(sys.stdin.read()))' < helper.py",
    "python boom.py",
    "python boom.py 2>/dev/null | cat",
    "python syntax.py; echo $?",
    "python -c 'x = (1,'; echo $?",
    "python -c 'def f():\n    return 1 / 0\nf()'",
    "python -m pkg a b; python -m pkg.mod; python -m pkg.mod 1; python -m nothere; python -m pkg.nothere",
    "python hooks.py; echo $?",
    "python -c 'import os, sys; sys.excepthook = lambda *a: os.write(1, b\"hook\\n\"); print(\"first\"); 1 / 0'; echo $?",
    "python -c 'import sys; print(\"lost?\"); sys.stdout.close(); 1 / 0'; echo $?; python -c 'import sys; sys.excepthook = None; 1 / 0'; echo $?; python -c 'import sys; sys.excepthook = lambda *a: 1 / 0; [][1]'; echo $?",
    "python -c 'raise ExceptionGroup(\"g\", [ValueError(1), KeyError(2)])'",
    "printf 'import sys\\nprint(1)\\nsys.exit(\"words\")' > e.py; python e.py; python -c 'import sys; print(1); sys.exit(\"words\")'; echo $?",
    "python -c 'from __future__ import annotations\nx: int = 3\nprint(__annotations__)'; python <<'EOF'\nprint(__file__)\ndef f(x: int): raise RuntimeError(x)\nf(1)\nEOF",
    "python -c 'import threading\nt = threading.Thread(target=lambda: 1 / 0); t.start(); t.join(); print(threading.main_thread().name, threading.active_count())' 2>&1 | grep -v 'Thread-'",
    "python missing.py; python -c; python --version; python -V; python -x say.py; python -I -c 'import sys; print(sys.flags.isolated)'; python -O -c 'assert False; print(1)'",
    "python -c 'import sys; sys.exit(3)'; echo $?; python -c 'import sys; sys.exit(\"words\")'; echo $?; python -c 'raise SystemExit'; echo $?; python -c 'import os; os._exit(9)'; echo $?; python -c 'import sys; sys.exit(300)'; echo $?; python -c 'import sys; sys.exit(-1)'; echo $?",
    "python -c 'import os, signal; os.kill(os.getpid(), signal.SIGTERM)'; echo $?; python -c 'import os, signal; os.kill(os.getpid(), signal.SIGINT)' 2>&1 | tail -1; echo $?; python -c 'raise KeyboardInterrupt' 2>/dev/null; echo $?",
    "ulimit -c 0; python -c 'import os; os.abort()'; echo $?; python -c 'import ctypes; ctypes.string_at(0)'; echo $?",
    "timeout 1 python -c 'import time; print(\"a\", flush=True); time.sleep(20)'; echo $?",
    "timeout -s INT 1 python -c 'import time\ntry: time.sleep(20)\nexcept KeyboardInterrupt: print(\"tidy\")'; echo $?",
    "timeout -s KILL 1 python -c 'import time, sys; print(\"b\", flush=True); time.sleep(20); open(\"late\", \"w\")'; echo $?; ls late",
    "timeout 5 python -c 'import signal, time, os\nsignal.signal(signal.SIGUSR1, lambda *a: (print(\"usr1\"), exit(4)))\nopen(\"up\", \"w\")\ntime.sleep(4)' & while [ ! -e up ]; do sleep 0.05; done; sleep 0.1; pkill -USR1 -x python; wait $!; echo $?; rm up",
    "python -c 'import time; time.sleep(0.5); print(\"bg\")' & python -c 'print(\"fg\")'; wait; echo done",
    "python -c 'import warnings; warnings.warn(\"old\", DeprecationWarning); warnings.warn(\"w\"); print(warnings.filters[-5:])'",
    "python -W ignore -c 'import warnings, sys; warnings.warn(\"w\"); print(sys.warnoptions)'; python -Werror -c 'import warnings; warnings.warn(\"w\")'; python -W error::DeprecationWarning -W ignore::UserWarning -c 'import warnings; warnings.warn(\"w\"); warnings.warn(\"d\", DeprecationWarning)'",
    "python -u -c 'import sys, os; sys.stdout.write(\"x\"); os.write(1, b\"y\"); sys.stdout.write(\"z\\n\")'; python -c 'import sys, os; sys.stdout.write(\"x\"); os.write(1, b\"y\"); sys.stdout.write(\"z\\n\")'",
    "python -c 'import sys; print(1); print(2, file=sys.stderr); print(3)' 2>&1",
    "python -c 'import sys; print(\"é✓\", sys.stdout.encoding, sys.stdout.line_buffering, sys.stderr.line_buffering, sys.stdout.isatty(), sys.__stdout__ is sys.stdout, sys.stdout.mode, sys.stdin.mode)' > o.txt; cat o.txt; python -c 'print(\"more\")' >> o.txt; cat o.txt; rm o.txt",
    "python -c 'print(\"x\\n\" * 100000)' | head -2; echo ${PIPESTATUS[0]}",
    "A=1 python -c 'import os; print(os.environ[\"A\"])'; PANDA_X=2 python -c 'import os; print(os.environ[\"PANDA_X\"])'; export B=3; python -c 'import os; print(os.getenv(\"B\"))'; env -i /opt/py/bin/python -c 'import os; print(sorted(os.environ))'",
    "PYTHONHASHSEED=0 python -c 'print(hash(\"a\"))'",
    "(ulimit -n 64; python -c 'import resource; print(resource.getrlimit(resource.RLIMIT_NOFILE))'); (umask 077; python -c 'import os; print(oct(os.umask(0)))'); nice -n 5 python -c 'import os; print(os.nice(0))'",
    "python -c 'import sys; print(open(sys.argv[1]).read())' <(echo through a pipe)",
    "python stack.py; python pick.py; python pool.py",
    "python -c 'import subprocess, sys; print(subprocess.run([sys.executable, \"-c\", \"print(5); raise SystemExit(6)\"], capture_output=True, text=True))'",
    "python -c 'import signal; print([signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGCHLD, signal.SIGPIPE, signal.SIGHUP)], signal.pthread_sigmask(0, []))'",
    "python -c 'import os; print(sorted(os.listdir(\"/proc/self/fd\")), os.getcwd())'",
    "python -c 'import logging; logging.warning(\"careful\"); logging.getLogger(\"x\").info(\"no\")'",
    "python -c 'import asyncio\nasync def f():\n    await asyncio.sleep(0.01); return 5\nprint(asyncio.run(f()))'",
    "python -c 'import numpy as np; a = np.arange(250000.).reshape(500, 500); print(float((a @ a.T)[3, 4]), float(np.linalg.norm(np.linalg.qr(a)[0])) > 1)'",
    "python -W ignore model.py; echo $?; cat out/manifest.json; sha1sum out/block.stl out/print/block.stl",
    "python -W ignore -m convert design 2>&1 | tail -3; python -m lint model.py; python -W ignore -m params_info",
    "env | grep -v PANDA_WARM | sort",
];

// What may differ: process numbers, times, addresses in memory, and the folder that
// importing build123d adds to the end of sys.path (a warm Python has it from the start).
const tidy = (s) => s.replaceAll(", '/opt/py/lib/python3.13/site-packages/lib3mf'", "").replace(/0x[0-9a-f]+/g, "0x").replace(/\b\d+(\.\d+)? ?(ms|s)\b/g, "T").replace(/bash: line (\d+): +\d+ /g, "bash: line $1: PID ").replace(/pid \d+/g, "pid");

test("a warm Python behaves as a fresh one", { skip, timeout: 600000 }, async (t) => {
    const dirs = [project(t), project(t)];
    for (const dir of dirs)
        for (const [name, text] of Object.entries(FILES)) {
            fs.mkdirSync(path.dirname(path.join(dir, name)), { recursive: true });
            fs.writeFileSync(path.join(dir, name), text);
        }
    for (const command of COMMANDS)
        await t.test(command.split("\n")[0].slice(0, 90), async () => {
            const a = await cold(dirs[0], command);
            const b = await warm(dirs[1], command);
            assert.equal(tidy(b.output), tidy(a.output));
            assert.equal(b.code, a.code);
        });
});

test("the program really runs in the warm Python, and edits are always seen", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    const loaded = "python -c 'import sys; print(\"build123d\" in sys.modules, \"panda\" in sys.modules)'";
    assert.equal((await cold(dir, loaded)).output, "False False\n");
    assert.equal((await warm(dir, loaded)).output, "True False\n");
    // Changed while the sandbox waits.
    fs.writeFileSync(path.join(dir, "part.py"), "print('old')");
    sandbox.prepare(dir);
    fs.writeFileSync(path.join(dir, "part.py"), "print('new')");
    assert.equal((await warm(dir, "python part.py; python -c 'import part'")).output, "new\nnew\n");
    // Random numbers differ between programs, as they do between fresh Pythons.
    const draw = "python -c 'import random, numpy; print(random.random(), numpy.random.rand())'";
    const [a, b] = (await warm(dir, `${draw}; ${draw}`)).output.trim().split("\n").map((l) => l.split(" "));
    assert.notEqual(a[0], b[0]);
    assert.notEqual(a[1], b[1]);
});

test("simulations keep OpenBLAS to one thread, though numpy loaded before they asked", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    const ask = `python -W ignore -c 'import simulation, ctypes, glob, numpy, os
here = os.path.dirname(os.path.dirname(numpy.__file__))
blas = ctypes.CDLL(glob.glob(here + "/numpy.libs/*openblas*")[0])
print(blas.scipy_openblas_get_num_threads64_())'`;
    assert.equal((await cold(dir, ask)).output, "1\n");
    assert.equal((await warm(dir, ask)).output, "1\n");
});

test("a project file named like a library is used, as in a fresh Python", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    fs.writeFileSync(path.join(dir, "colorsys.py"), "MINE = 1");
    fs.writeFileSync(path.join(dir, "use.py"), "import sys, colorsys; print(colorsys.MINE, 'build123d' in sys.modules)");
    fs.mkdirSync(path.join(dir, "trimesh"));
    fs.writeFileSync(path.join(dir, "trimesh", "__init__.py"), "MINE = 2");
    assert.equal((await warm(dir, "python use.py; python -c 'import trimesh; print(trimesh.MINE)'")).output, "1 False\n2\n");
});

test("each command gets a new sandbox", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    const first = await warm(dir, "echo secret > /tmp/left; (sleep 30; echo late > /work/late) & ls -A /tmp; echo $BASH_VERSION > v");
    assert.equal(first.output, "left\n");
    const second = await warm(dir, "ls -A /tmp; ps ax -o comm= | grep -c sleep; touch /opt/lib/x /usr/x; python -c 'import socket; socket.create_connection((\"1.1.1.1\", 53), 2)' 2>&1 | tail -1");
    assert.match(second.output, /^0\ntouch: .*Read-only file system\ntouch: .*Read-only file system\nOSError: \[Errno 101\] Network is unreachable\n$/);
});

test("timeouts and Stop end a program in the warm Python", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    const loop = "python -c 'import time\nwhile True:\n    open(\"beat\", \"a\").write(\".\"); time.sleep(0.02)'";
    const quiet = async () => {
        const size = () => fs.statSync(path.join(dir, "beat")).size;
        await sleep(100);
        const before = size();
        assert.ok(before > 0);
        await sleep(300);
        assert.equal(size(), before);
        fs.rmSync(path.join(dir, "beat"));
    };
    const r = await warm(dir, loop, { timeoutMs: 1000 });
    assert.ok(r.timedOut);
    await quiet();
    const stop = new AbortController();
    const started = path.join(dir, "beat");
    const watch = setInterval(() => fs.existsSync(started) && stop.abort(), 50);
    t.after(() => clearInterval(watch));
    assert.ok(!(await warm(dir, loop, { signal: stop.signal })).timedOut);
    await quiet();
});

test("a command works while the warm Python is starting, missing or killed", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    sandbox.prepare(dir);
    assert.equal((await sandbox.run(dir, "python -c 'print(1)'", { onOutput: null })).output, "1\n"); // too early
    assert.equal((await warm(dir, "pkill -KILL panda-warm; sleep 0.1; python -c 'print(2)'")).output, "2\n");
    const r = await warm(dir, "(sleep 0.3; pkill -KILL -o panda-warm) & python -c 'import time; time.sleep(5)'; echo $?");
    assert.equal(r.output, "137\n");
    // Killed while it waits: the next command starts a sandbox of its own.
    sandbox.prepare(dir);
    const spare = sandbox.spares.get(dir);
    await sleep(200);
    spare.child.kill("SIGKILL");
    await sleep(200);
    assert.ok(!sandbox.spares.has(dir));
    assert.equal((await sandbox.run(dir, "python -c 'print(3)'", { onOutput: null })).output, "3\n");
});

test("a replaced project folder gets a new sandbox", { skip, timeout: 120000 }, async (t) => {
    const dir = project(t);
    fs.writeFileSync(path.join(dir, "a"), "old");
    sandbox.prepare(dir);
    fs.renameSync(dir, dir + ".gone");
    t.after(() => fs.rmSync(dir + ".gone", { force: true, recursive: true }));
    fs.mkdirSync(dir);
    fs.writeFileSync(path.join(dir, "a"), "new");
    assert.equal((await sandbox.run(dir, "cat a", { onOutput: null })).output, "new");
});

test("only a few sandboxes wait at once, and none with PANDA_WARM=0", { skip }, async (t) => {
    const dirs = [project(t), project(t), project(t)];
    for (const dir of dirs) sandbox.prepare(dir);
    assert.ok(sandbox.spares.size <= 2 && !sandbox.spares.has(dirs[0]) && sandbox.spares.has(dirs[2]));
    sandbox.discard(dirs[2]);
    process.env.PANDA_WARM = "0";
    t.after(() => delete process.env.PANDA_WARM);
    sandbox.prepare(dirs[2]);
    assert.ok(!sandbox.spares.has(dirs[2]));
});
