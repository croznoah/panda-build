"""Bridge Electron's pipes to a controlling terminal inside the sandbox (Linux, macOS)."""
import errno
import json
import os
import select
import sys
import termios

pid, master = os.forkpty()
if not pid:
    termios.tcsetwinsize(0, (int(sys.argv[1]), int(sys.argv[2])))
    bash = os.environ.get("PANDA_BASH") or "/bin/bash"
    lib = os.environ.get("PANDA_LIB", "/opt/lib")
    os.execv(bash, ["bash", "--noprofile", "--rcfile", os.path.join(lib, "terminal.bash"), "-i"])

# Never block on pastes while the shell is waiting for us to drain output.
os.set_blocking(master, False)
frames = bytearray()
pending = bytearray()
while True:
    ready, writable, _ = select.select([0, master], [master] if pending else [], [])
    if 0 in ready:
        chunk = os.read(0, 65536)
        if not chunk:
            break
        frames.extend(chunk)
        while b"\n" in frames:
            line, _, frames = frames.partition(b"\n")
            event = json.loads(line)
            if "data" in event:
                pending.extend(event["data"].encode())
            else:
                termios.tcsetwinsize(master, (event["rows"], event["cols"]))
    try:
        if master in ready:
            data = os.read(master, 65536)
            if not data:
                break
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        if writable:
            del pending[:os.write(master, pending)]
    except BlockingIOError:
        continue
    except OSError as error:
        if error.errno == errno.EIO:  # Linux PTY closes when the shell exits.
            break
        raise
os.close(master)
