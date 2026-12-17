"""Hands a starting `python` to the warm one in this sandbox (warm.py), if it can.

sitecustomize calls hand_over() before the program starts. When the warm process
accepts, a copy of it with the CAD libraries already imported runs the program on
this process's files, and this process only passes signals on and ends as the copy
ended. Otherwise hand_over() returns and Python starts as usual.

Every `python` in the sandbox runs this first, so it uses built-in modules only.
"""
import marshal
import os
import sys

NAME = b"\0panda-warm"  # an abstract socket: only this sandbox's network namespace has it


def parse(argv):
    """(warning options, unbuffered, kind, target, rest) of a Python command line, or
    None when it uses anything but -W, -u and one of: a script, -c, -m, stdin."""
    args, options, unbuffered = list(argv[1:]), [], False
    while args:
        a = args.pop(0)
        if a == "-W" and args:
            options.append(args.pop(0))
        elif a.startswith("-W") and len(a) > 2:
            options.append(a[2:])
        elif a == "-u":
            unbuffered = True
        elif a in ("-c", "-m") and args:
            return options, unbuffered, a, args.pop(0), args
        elif a == "-":
            return options, unbuffered, "-", "-", args
        elif a.startswith("-"):
            return None
        else:
            return options, unbuffered, "file", a, args
    return options, unbuffered, "-", "", []


def surroundings():
    """What a process inherits besides its files and environment. Compared with the
    warm process's own: a limit or priority set for one command must hold for it."""
    import resource

    mask = os.umask(0o22)
    os.umask(mask)
    limits = sorted((n, *resource.getrlimit(getattr(resource, n))) for n in dir(resource) if n.startswith("RLIMIT_"))
    return [mask, os.nice(0), sorted(os.sched_getaffinity(0)), [list(x) for x in limits]]


def hand_over():
    parsed = parse(sys.orig_argv)
    # Libraries add filters of their own, which -W options other than ignore could meet.
    if parsed is None or set(parsed[0]) - {"ignore"} or any(os.isatty(fd) for fd in range(3)):
        return
    # Files beyond the three standard ones, as with python x.py <(command), stay here.
    if any(int(fd) > 2 and _inherited(int(fd)) for fd in os.listdir("/proc/self/fd")):
        return
    import _signal
    import _socket

    sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    ignored = [s for s in (_signal.SIGINT, _signal.SIGQUIT, _signal.SIGTERM, _signal.SIGHUP) if _signal.getsignal(s) == _signal.SIG_IGN]
    try:
        accepted = _offer(sock, parsed, ignored)
    except OSError:
        accepted = False  # not ready yet
    if not accepted:
        sock.close()
        return
    try:
        _follow(sock, ignored)
    finally:
        os._exit(137)  # it is running: never start it a second time here


def _offer(sock, parsed, ignored):
    """Send the program over; True when the warm process runs it."""
    import _socket

    sock.connect(NAME)
    body = marshal.dumps({
        "parsed": parsed, "argv": sys.orig_argv, "executable": sys.executable, "cwd": os.getcwd(),
        "env": dict(os.environ), "surroundings": surroundings(), "ignored": ignored,
    })
    fds = b"".join(fd.to_bytes(4, sys.byteorder) for fd in range(3))
    sock.sendmsg([len(body).to_bytes(8, "big")], [(_socket.SOL_SOCKET, _socket.SCM_RIGHTS, fds)])
    sock.sendall(body)
    return sock.recv(1) == b"y"


def _follow(sock, ignored):
    """Pass signals to the program and end as it ends."""
    import _signal

    def forward(number, frame):
        try:
            sock.sendall(bytes([number]))
        except OSError:
            pass  # it has just ended

    for s in range(1, 32):
        if s not in (_signal.SIGKILL, _signal.SIGSTOP, _signal.SIGCHLD, _signal.SIGCONT, _signal.SIGPIPE, _signal.SIGTSTP, _signal.SIGTTIN,
                     _signal.SIGTTOU, _signal.SIGWINCH, _signal.SIGURG) and s not in ignored:
            _signal.signal(s, forward)
    status = b""
    while len(status) < 4:
        part = sock.recv(4 - len(status))
        if not part:
            return  # the warm process was killed
        status += part
    code = int.from_bytes(status, "big", signed=True)
    if code < 0:  # ended by a signal: end the same way
        if -code != _signal.SIGKILL:
            _signal.signal(-code, _signal.SIG_DFL)
        os.kill(os.getpid(), -code)
    os._exit(code if code >= 0 else 128 - code)


def _inherited(fd):
    try:
        return os.get_inheritable(fd)
    except OSError:
        return False  # the one that listed the folder
