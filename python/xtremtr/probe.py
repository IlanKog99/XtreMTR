"""ICMP echo with a controllable TTL, via iphlpapi.dll.

Setting IP_OPTION_INFORMATION.Ttl on IcmpSendEcho is what turns a ping API into a
traceroute: an intermediate router whose TTL budget runs out answers with
IP_TTL_EXPIRED_TRANSIT and identifies itself. This needs no raw socket, and therefore
no administrator rights.

This module imports on any platform. It only raises when probing is attempted, so the
GUI can be developed and screenshotted on Linux.
"""

import ctypes
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass

IS_WINDOWS = sys.platform == "win32"

IP_SUCCESS = 0
IP_DEST_NET_UNREACHABLE = 11002
IP_DEST_HOST_UNREACHABLE = 11003
IP_DEST_PROT_UNREACHABLE = 11004
IP_DEST_PORT_UNREACHABLE = 11005
IP_REQ_TIMED_OUT = 11010
IP_TTL_EXPIRED_TRANSIT = 11013

# An ICMP Destination Unreachable is a *responding* hop that reports why it could not
# forward the probe. It may come from the target itself or from a mid-path router, so
# the probe does not call it "reached" - the engine decides that by comparing the
# responder to the target IP. Each code maps to a short reason shown beside the hop.
_REASON = {
    IP_DEST_NET_UNREACHABLE: "no route",
    IP_DEST_HOST_UNREACHABLE: "host unreachable",
    IP_DEST_PROT_UNREACHABLE: "protocol unreachable",
    IP_DEST_PORT_UNREACHABLE: "port unreachable",
}
_DEST_UNREACHABLE = frozenset(_REASON)

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class ProbeUnavailable(RuntimeError):
    """Probing cannot work in this environment."""


@dataclass(frozen=True)
class ProbeResult:
    status: int
    rtt_ms: float | None
    from_ip: str | None
    reached: bool  # True only when the destination itself answered
    reason: str = ""  # non-empty for a Destination Unreachable responder


class _IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class _ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [
        ("Address", ctypes.c_uint32),
        ("Status", ctypes.c_ulong),
        ("RoundTripTime", ctypes.c_ulong),
        ("DataSize", ctypes.c_ushort),
        ("Reserved", ctypes.c_ushort),
        ("Data", ctypes.c_void_p),
        ("Options", _IP_OPTION_INFORMATION),
    ]


_icmp = None
if IS_WINDOWS:
    # use_last_error=True is required for ctypes.get_last_error() below to return
    # the real Win32 GetLastError(). Without it, it reads a private ctypes value
    # that is never populated - so a zero-reply IcmpSendEcho would report status 0
    # (IP_SUCCESS) and every intermediate hop would look like the destination.
    _icmp = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
    _icmp.IcmpCreateFile.restype = ctypes.c_void_p
    _icmp.IcmpCloseHandle.argtypes = [ctypes.c_void_p]
    _icmp.IcmpCloseHandle.restype = ctypes.c_bool
    _icmp.IcmpSendEcho.argtypes = [
        ctypes.c_void_p,                        # IcmpHandle
        ctypes.c_uint32,                        # DestinationAddress
        ctypes.c_void_p,                        # RequestData
        ctypes.c_ushort,                        # RequestSize
        ctypes.POINTER(_IP_OPTION_INFORMATION), # RequestOptions
        ctypes.c_void_p,                        # ReplyBuffer
        ctypes.c_ulong,                         # ReplySize
        ctypes.c_ulong,                         # Timeout
    ]
    _icmp.IcmpSendEcho.restype = ctypes.c_ulong

# One handle per thread: IcmpSendEcho is not safe to call concurrently on a shared handle.
_tls = threading.local()


def preflight() -> None:
    """Raise ProbeUnavailable if a probe could not possibly succeed here."""
    if not IS_WINDOWS:
        raise ProbeUnavailable(
            "XtreMTR needs Windows to send probes - it uses iphlpapi.dll "
            f"(this machine reports platform '{sys.platform}'). "
            "The interface still works so themes and layouts can be previewed."
        )
    _handle()


def _handle():
    handle = getattr(_tls, "handle", None)
    if handle is None:
        handle = _icmp.IcmpCreateFile()
        if not handle or handle == INVALID_HANDLE_VALUE:
            raise ProbeUnavailable(
                f"IcmpCreateFile failed (Windows error {ctypes.get_last_error()})"
            )
        _tls.handle = handle
    return handle


def _to_ip(addr: int) -> str | None:
    # IPAddr is already in network byte order; pack it little-endian to get those bytes back.
    if not addr:
        return None
    return socket.inet_ntoa(struct.pack("<I", addr))


def send_echo(dest_ip: str, ttl: int, timeout_ms: int, size: int) -> ProbeResult:
    """Send one echo toward dest_ip with the given TTL. Never raises on network failure."""
    if not IS_WINDOWS:
        preflight()

    handle = _handle()
    # b"a" is 0x61; from_buffer_copy avoids splatting `size` positional args (250x faster
    # at 1472 bytes, which matters at a 0.1s interval across 64 hops).
    payload = (ctypes.c_ubyte * size).from_buffer_copy(b"a" * size)
    options = _IP_OPTION_INFORMATION(Ttl=ttl, Tos=0, Flags=0, OptionsSize=0, OptionsData=None)

    reply_size = ctypes.sizeof(_ICMP_ECHO_REPLY) + size + 256
    reply_buf = ctypes.create_string_buffer(reply_size)  # zeroed, so an untouched
                                                         # Address field reads as 0

    count = _icmp.IcmpSendEcho(
        handle,
        ctypes.c_uint32(struct.unpack("<I", socket.inet_aton(dest_ip))[0]),
        ctypes.cast(payload, ctypes.c_void_p),
        ctypes.c_ushort(size),
        ctypes.byref(options),
        ctypes.cast(reply_buf, ctypes.c_void_p),
        ctypes.c_ulong(reply_size),
        ctypes.c_ulong(timeout_ms),
    )

    reply = ctypes.cast(reply_buf, ctypes.POINTER(_ICMP_ECHO_REPLY)).contents
    if count > 0:
        status = int(reply.Status)
    else:
        # Windows is inconsistent here: some versions report a TTL expiry as zero replies
        # plus a status in GetLastError, others as one reply carrying the status. Read the
        # error, but still trust the buffer for the address - it is usually populated, and
        # the buffer was zeroed so an untouched field simply yields None.
        status = ctypes.get_last_error()
        if status == IP_SUCCESS:
            # No replies cannot be a success. If the error is 0 anyway (a stale or
            # unset GetLastError), reading it as IP_SUCCESS would hand back a
            # zero-RTT hit on the zeroed buffer, and the engine would latch
            # _final_ttl on a phantom destination. Call it a timeout instead.
            status = IP_REQ_TIMED_OUT

    from_ip = _to_ip(int(reply.Address))
    if status == IP_SUCCESS:
        return ProbeResult(status, float(reply.RoundTripTime), from_ip or dest_ip, True)
    if status in _DEST_UNREACHABLE and from_ip:
        # A responding hop that could not forward the probe. reached=False: only the
        # engine can tell whether this responder is the target, so a mid-path
        # unreachable must not latch the final hop. Carry the reason for the display.
        return ProbeResult(status, float(reply.RoundTripTime), from_ip, False, _REASON[status])
    if status == IP_TTL_EXPIRED_TRANSIT and from_ip:
        return ProbeResult(status, float(reply.RoundTripTime), from_ip, False)
    return ProbeResult(status, None, None, False)


def close_thread_handle() -> None:
    """Release this thread's handle. Called by workers as they exit."""
    handle = getattr(_tls, "handle", None)
    if handle is not None and IS_WINDOWS:
        _icmp.IcmpCloseHandle(handle)
    _tls.handle = None


# -- destination probe (no admin, cross-platform) --------------------------
#
# ICMP discovers the path; tcp/udp mode adds a plain-socket probe of the target
# itself on the chosen port. A connect/datagram needs no raw socket, so no admin.
# "ok" means the host gave a definitive answer (open OR closed) - that counts as a
# received reply with a real rtt. "filtered"/"no response" is a lost probe.


@dataclass(frozen=True)
class DestResult:
    ok: bool                 # reached: the host answered (open|closed)
    rtt_ms: float | None     # set only when ok; a miss carries no timing
    note: str                # e.g. "tcp :443 open"


def _classify_dest(proto: str, port: int, refused: bool, timed_out: bool,
                   got_data: bool) -> DestResult:
    """Pure map from a socket outcome to (reached?, note). rtt is timed by the caller,
    so this stays testable off-network. `timed_out` is unused for udp (silence is the
    default there) but kept in the signature to mirror Go's classifyDest."""
    if proto == "tcp":
        if refused:
            return DestResult(True, None, f"tcp :{port} closed")
        if timed_out:
            return DestResult(False, None, f"tcp :{port} filtered")
        return DestResult(True, None, f"tcp :{port} open")
    # udp
    if refused:
        return DestResult(True, None, f"udp :{port} closed")
    if got_data:
        return DestResult(True, None, f"udp :{port} open")
    return DestResult(False, None, f"udp :{port} no response")


def probe_dest(target: str, port: int, proto: str, timeout_ms: int) -> DestResult:
    """Probe target:port once via proto ("tcp"|"udp"). Never raises on network failure."""
    proto = proto.lower()
    timeout = max(0.001, timeout_ms / 1000.0)
    refused = timed_out = got_data = False
    started = time.monotonic()
    family = socket.SOCK_STREAM if proto == "tcp" else socket.SOCK_DGRAM
    sock = socket.socket(socket.AF_INET, family)
    sock.settimeout(timeout)
    try:
        sock.connect((target, port))
        if proto == "udp":
            # An empty datagram, then wait: data back = open, ICMP port-unreachable
            # surfaces as ECONNREFUSED on send/recv = closed, silence = no response.
            sock.send(b"\x00")
            sock.recv(1024)
            got_data = True
    except (socket.timeout, TimeoutError):
        timed_out = True
    except ConnectionRefusedError:
        refused = True
    except ConnectionResetError:
        # A closed UDP port's ICMP port-unreachable surfaces as ECONNREFUSED on
        # Linux but ECONNRESET on Windows (the deploy target). Count it as closed
        # for udp; a TCP reset is not a clean "closed", so treat that as filtered.
        if proto == "udp":
            refused = True
        else:
            timed_out = True
    except OSError:
        # Unreachable / network down etc.: treat as a lost probe (filtered/no response).
        timed_out = True
    finally:
        sock.close()

    result = _classify_dest(proto, port, refused, timed_out, got_data)
    rtt = (time.monotonic() - started) * 1000.0 if result.ok else None
    return DestResult(result.ok, rtt, result.note)
