"""A Python with the CAD libraries already imported, waiting to run one sandbox's commands.

Importing build123d takes about a second, and every command the agent runs used to
pay it again. src/main/sandbox.js starts the next command's sandbox ahead of time
with this process in it; `python` in the command hands itself over (warm_client.py)
and a fork of this process runs it. The sandbox still belongs to that one command
and ends with it.

The fork must be indistinguishable from a fresh Python, so this process
 - only imports: it never builds or meshes (that would start OpenCascade's threads,
   and a fork that then used them would hang);
 - imports none of Panda's own modules and nothing from the project, so an edit to
   either is always picked up;
 - refuses (the program then starts as usual) whatever it cannot reproduce: changed
   environment variables or limits, and projects with a file named like a library.

scripts/warm.test.mjs compares the two, output for output.
"""
import gc
import marshal
import os
import sys
import warnings

import warm_client

# Set by the shell, or read by Panda's modules only (which are imported after the fork).
OWN_ENV = {"PWD", "OLDPWD", "SHLVL", "_"}

_base_filters = list(warnings.filters)
_base_env = dict(os.environ)
del sys.path[0]  # this file's folder: the program's own goes there


def _preload():
    import build123d  # noqa: F401
    import trimesh  # noqa: F401


def _env(env):
    return {k: v for k, v in env.items() if k not in OWN_ENV and not k.startswith("PANDA_")}


def _first_path(kind, target, cwd):
    """What Python puts at the front of sys.path."""
    if kind == "file":
        return os.path.dirname(os.path.realpath(os.path.join(cwd, target)))
    return cwd if kind == "-m" else ""


def _shadows(folder, names):
    """True when folder has a module named like one of names: a fresh Python would
    have imported that one instead."""
    for entry in os.scandir(folder):
        stem, dot, ext = entry.name.partition(".")
        if stem in names and (ext.endswith(("py", "pyc", "so")) if dot else os.path.exists(os.path.join(entry.path, "__init__.py"))):
            return True
    return False


def _accepts(job, names, surroundings):
    _, _, kind, target, _ = job["parsed"]
    if _env(job["env"]) != _env(_base_env) or job["surroundings"] != surroundings:
        return False
    if kind == "file" and not (target.endswith(".py") and os.path.isfile(os.path.join(job["cwd"], target))):
        return False
    return not _shadows(_first_path(kind, target, job["cwd"]) or job["cwd"], names)


def _receive(conn):
    """The request and the program's stdin, stdout and stderr."""
    import socket

    conn.settimeout(5)
    head, fds, _, _ = socket.recv_fds(conn, 8, 3)
    try:
        if len(head) < 8 or len(fds) != 3:
            raise OSError("incomplete request")
        size, body = int.from_bytes(head, "big"), bytearray()
        while len(body) < size:
            part = conn.recv(min(1 << 16, size - len(body)))
            if not part:
                raise OSError("incomplete request")
            body += part
        return marshal.loads(body), fds
    except BaseException:
        for fd in fds:
            os.close(fd)
        raise


def serve():
    """Accept programs until the sandbox ends. Returns only in a fork: its job."""
    import selectors
    import signal
    import socket

    names = {m.partition(".")[0] for m in sys.modules} - {"__main__"}
    surroundings = warm_client.surroundings()
    gc.collect()
    gc.freeze()  # keeps the collector from copying this memory in every fork
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    wake_read, wake_write = socket.socketpair()
    wake_read.setblocking(False)
    wake_write.setblocking(False)
    signal.signal(signal.SIGCHLD, lambda *_: None)
    signal.set_wakeup_fd(wake_write.fileno(), warn_on_full_buffer=False)
    selector = selectors.DefaultSelector()
    selector.register(listener, selectors.EVENT_READ)
    selector.register(wake_read, selectors.EVENT_READ)
    running = {}  # connection -> pid
    listener.bind(warm_client.NAME)
    listener.listen(64)
    while True:
        for key, _ in selector.select():
            ready = key.fileobj
            if ready is listener:
                conn, _ = listener.accept()
                fds = []
                try:
                    job, fds = _receive(conn)
                    if not _accepts(job, names, surroundings):
                        raise OSError("not one for a fork")
                    pid = os.fork()
                except Exception:
                    for fd in fds:
                        os.close(fd)
                    conn.close()  # the program starts as usual
                    continue
                if pid == 0:
                    signal.set_wakeup_fd(-1)
                    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
                    selector.close()
                    for s in (listener, wake_read, wake_write, conn, *running):
                        s.close()
                    for target, fd in enumerate(fds):
                        os.dup2(fd, target)
                        os.close(fd)
                    return job
                for fd in fds:
                    os.close(fd)
                running[conn] = pid
                selector.register(conn, selectors.EVENT_READ)
                _send(conn, b"y")
            elif ready is wake_read:
                try:
                    while wake_read.recv(4096):
                        pass
                except BlockingIOError:
                    pass
                for conn, pid in list(running.items()):
                    done, status = os.waitpid(pid, os.WNOHANG)
                    if done:
                        _send(conn, os.waitstatus_to_exitcode(status).to_bytes(4, "big", signed=True))
                        if conn in selector.get_map():
                            selector.unregister(conn)
                        conn.close()
                        del running[conn]
            elif ready in running:
                # Signals the program's own process got, or its end (killed outright).
                try:
                    signals = ready.recv(64) or bytes([signal.SIGKILL])
                except OSError:
                    signals = bytes([signal.SIGKILL])
                for number in signals:
                    os.kill(running[ready], number)
                if signals[-1] == signal.SIGKILL:
                    selector.unregister(ready)  # its end still arrives as SIGCHLD


def _send(conn, data):
    try:
        conn.sendall(data)
    except OSError:
        pass  # the program's own process is gone


def _streams(unbuffered):
    """Fresh sys.stdin, stdout and stderr, as Python makes them, on the program's files."""
    import io

    for fd, name in enumerate(("stdin", "stdout", "stderr")):
        old = getattr(sys, name)
        mode = "rb" if fd == 0 else "wb"
        raw = io.FileIO(fd, mode, closefd=False)
        raw.name = f"<{name}>"
        if fd == 0:
            buffer = io.BufferedReader(raw)
        else:
            buffer = raw if unbuffered else io.BufferedWriter(raw)
        new = io.TextIOWrapper(buffer, old.encoding, old.errors, "\n" if fd else None, line_buffering=fd == 2, write_through=unbuffered and fd > 0)
        new.mode = mode[0]
        setattr(sys, name, new)
        setattr(sys, f"__{name}__", new)


def prepare(job):
    """Make this fork what a fresh Python would be at the program's first line."""
    import importlib
    import signal

    options, unbuffered, kind, target, rest = job["parsed"]
    for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTERM, signal.SIGHUP):
        usual = signal.default_int_handler if number == signal.SIGINT else signal.SIG_DFL
        signal.signal(number, signal.SIG_IGN if number in job["ignored"] else usual)
    os.chdir(job["cwd"])
    os.environ.clear()
    os.environ.update(job["env"])
    _streams(unbuffered)

    sys.orig_argv[:] = job["argv"]
    sys.executable = job["executable"]
    sys.argv[:] = [target if kind == "file" or kind == "-" else kind, *rest]
    sys.path.insert(0, _first_path(kind, target, job["cwd"]))
    importlib.invalidate_caches()

    # -W options go in front of Python's own filters, and libraries' in front of those
    # (a library that sets one of Python's own again moves it to the front).
    now = warnings.filters
    n = next(i for i in range(len(now) + 1) if now[i:] == [f for f in _base_filters if f not in now[:i]])
    added = now[:n]
    warnings.filters[:] = _base_filters
    sys.warnoptions[:] = options
    warnings._processoptions(options)
    warnings.filters[0:0] = added

    numpy = sys.modules.get("numpy")
    if numpy is not None:
        numpy.random.seed()  # every fork would draw the same numbers (Python's random reseeds itself)


def program(job):
    """The program as a function to call, with __main__ set up for it."""
    import builtins
    import types

    _, _, kind, target, _ = job["parsed"]
    main = types.ModuleType("__main__")
    main.__builtins__ = builtins
    main.__annotations__ = {}
    sys.modules["__main__"] = main
    if kind == "-m":
        import runpy

        return lambda: runpy._run_module_as_main(target)
    if kind == "file":
        from importlib.machinery import SourceFileLoader

        name = os.path.join(job["cwd"], target)
        main.__file__, main.__cached__ = name, None
        main.__loader__ = SourceFileLoader("__main__", name)

        def source():
            with open(name, "rb") as f:
                return f.read()
    else:
        from importlib.machinery import BuiltinImporter

        main.__loader__ = BuiltinImporter
        name = "<stdin>" if kind == "-" else "<string>"
        if kind == "-":
            main.__file__, main.__cached__ = name, None
            source = sys.stdin.buffer.read
        else:
            def source():
                return target

    def call():
        text = source()
        code = compile(text, name, "exec", dont_inherit=True)
        if kind == "-c":  # Python shows the lines of a -c program in tracebacks
            import linecache

            linecache._register_code(code, text, name)
            exec(code, main.__dict__)
            return
        try:
            exec(code, main.__dict__)
        finally:
            _flush()  # Python does after a file or stdin, so output comes before the error

    return call


def run(call):
    """Call the program and report an error as Python does, without this file's frames.
    Returns the exit status."""
    try:
        call()
        return 0
    except SystemExit as e:
        return _status(e)
    except BaseException as e:
        error = _trimmed(e)
    sys.last_exc, sys.last_type, sys.last_value, sys.last_traceback = error, type(error), error, error.__traceback__
    try:
        sys.excepthook(type(error), error, error.__traceback__)
    except SystemExit as e:
        return _status(e)
    except BaseException as e:
        failure = _trimmed(e)
        failure.__context__ = None
        print("Error in sys.excepthook:", file=sys.stderr)
        sys.__excepthook__(type(failure), failure, failure.__traceback__)
        print("\nOriginal exception was:", file=sys.stderr)
        sys.__excepthook__(type(error), error, error.__traceback__)
    if isinstance(error, KeyboardInterrupt):
        import atexit
        import signal

        atexit._run_exitfuncs()
        sys.stdout.flush()
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
    return 1


def _status(stop):
    """What sys.exit() was asked for. A message is printed here: Python flushes the
    output of a file first, which this is and a -c program is not."""
    if stop.code is None or isinstance(stop.code, int):
        return stop.code or 0
    print(stop.code, file=sys.stderr)
    return 1


def _trimmed(error):
    trace = error.__traceback__
    while trace is not None and trace.tb_frame.f_code.co_filename == __file__:
        trace = trace.tb_next
    return error.with_traceback(trace)


def _flush():
    for stream in (sys.stderr, sys.stdout):
        try:
            stream.flush()
        except Exception:
            pass


def _end_with(parent):
    """Die when the shell that started this does, as the sandbox should."""
    import ctypes
    import signal

    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG; forks do not inherit it
    if os.getppid() != parent:
        os._exit(0)


if __name__ == "__main__":
    _end_with(int(sys.argv[1]))
    with open("/proc/self/comm", "w") as _f:
        _f.write("panda-warm")  # so that pkill python in a command finds only its own
    _preload()
    _job = serve()
    prepare(_job)
    sys.exit(run(program(_job)))
