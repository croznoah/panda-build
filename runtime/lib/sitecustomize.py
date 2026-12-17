"""Loaded by Python at startup (runtime/lib is on PYTHONPATH).

In a sandbox with a warm Python waiting (PANDA_WARM=1, see warm.py) the program is
handed to it here.

On macOS the Seatbelt profile already cuts the network, and on Linux bubblewrap
does. Windows has no sandbox, so when PANDA_BLOCK_NET=1 this refuses outgoing
socket connections from Python, the tool the agent uses for everything. Local
socketpairs (used by asyncio and multiprocessing) keep working.

An error with a known fix gets a line saying so under its traceback (error_hints.py).
"""
import os
import sys

if os.environ.get("PANDA_WARM") == "1":
    try:
        import warm_client

        warm_client.hand_over()
    except Exception:
        pass  # not ready or gone: start as usual


def _with_hint(kind, error, trace):
    sys.__excepthook__(kind, error, trace)
    if not isinstance(error, Exception):
        return  # an interrupt: importing here would change the exit status
    try:
        import error_hints

        error_hints.show(error, trace)
    except Exception:
        pass  # the traceback is already printed


sys.excepthook = _with_hint

if os.environ.get("PANDA_BLOCK_NET") == "1":
    import socket

    _connect = socket.socket.connect
    _connect_ex = socket.socket.connect_ex

    def _local(address):
        if isinstance(address, (str, bytes)):
            return True  # AF_UNIX path
        host = address[0] if isinstance(address, tuple) and address else ""
        return host in ("127.0.0.1", "::1", "localhost")

    def connect(self, address):
        if not _local(address):
            raise PermissionError("Network access is disabled in the Panda Build terminal. Use the browser tools.")
        return _connect(self, address)

    def connect_ex(self, address):
        if not _local(address):
            return 13  # EACCES
        return _connect_ex(self, address)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex

    _getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if host not in (None, "127.0.0.1", "::1", "localhost"):
            raise socket.gaierror(socket.EAI_NONAME, "Network access is disabled in the Panda Build terminal.")
        return _getaddrinfo(host, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo
