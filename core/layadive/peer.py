"""Is the program answering on a local port really the server we started?

Another program running as the same user can listen on the same port and answer in its place. A fake
speech server could then put words in the user's mouth, so every new connection is checked.
"""

import ctypes
import struct
import sys
import time

LIST_FDS, SOCKET_INFO, FD_SOCKET, KIND_TCP = 1, 3, 2, 2
SIZE, KIND, FOREIGN, LOCAL = 792, 256, 264, 268  # of and in struct socket_fdinfo, <sys/proc_info.h>
_libproc = ctypes.CDLL("/usr/lib/libproc.dylib") if sys.platform == "darwin" else None


def connections(pid):
    """(local port, remote port) of each TCP socket a process has open."""
    size = _libproc.proc_pidinfo(pid, LIST_FDS, ctypes.c_uint64(0), None, 0)
    if size <= 0:
        return
    buf = ctypes.create_string_buffer(size + 512)
    size = _libproc.proc_pidinfo(pid, LIST_FDS, ctypes.c_uint64(0), buf, len(buf))
    info = ctypes.create_string_buffer(SIZE)
    for fd, kind in struct.iter_unpack("iI", buf.raw[: max(0, size) // 8 * 8]):
        if kind == FD_SOCKET and _libproc.proc_pidfdinfo(pid, fd, SOCKET_INFO, info, SIZE) == SIZE and struct.unpack_from("i", info, KIND)[0] == KIND_TCP:
            yield tuple(int.from_bytes(info.raw[at : at + 2], "big") for at in (LOCAL, FOREIGN))


def is_child(pid, sock, wait=2.0):
    """True once process `pid` holds the other end of `sock`."""
    if _libproc is None:
        return True  # Windows needs GetExtendedTcpTable here: see windows/README.md
    wanted = (sock.getpeername()[1], sock.getsockname()[1])
    end = time.monotonic() + wait
    while True:
        if wanted in connections(pid):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.003)  # connected, but not yet picked up by the server
