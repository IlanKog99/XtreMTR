"""Probe-layer tests. Run: python3 -m xtremtr.test_probe [name-filter]

send_echo's decision logic - byte order, status branching, the `reached` rule - is
plain Python, so it is tested here on Linux against a stand-in for iphlpapi.dll.
Only the ctypes marshalling itself needs real Windows.
"""

import contextlib
import ctypes
import socket
import sys

from . import probe
from .test_engine import run_tests


def _addr(ip: str) -> int:
    """The integer iphlpapi puts in ICMP_ECHO_REPLY.Address for `ip` (network order)."""
    return int.from_bytes(socket.inet_aton(ip), "little")


class _FakeIcmp:
    """Stand-in for iphlpapi.dll: records each call and writes one canned reply."""

    def __init__(self, count=1, status=probe.IP_SUCCESS, rtt=0, address=0, last_error=0):
        self.count = count
        self.status = status
        self.rtt = rtt
        self.address = address
        self.last_error = last_error
        self.calls = []
        self.closed = []

    def IcmpCreateFile(self):
        return 0x1234

    def IcmpCloseHandle(self, handle):
        self.closed.append(handle)
        return True

    def IcmpSendEcho(self, handle, dest, data, size, options, reply, reply_size, timeout):
        self.calls.append({
            "handle": handle,
            "dest": dest.value,
            "size": size.value,
            "ttl": options._obj.Ttl,
            "timeout": timeout.value,
            "reply_size": reply_size.value,
            "payload": ctypes.string_at(data, size.value),
        })
        # address=0 models a reply buffer Windows never touched, which is the whole
        # point of send_echo zeroing it - so only write when there is something to say.
        if self.count or self.address:
            out = ctypes.cast(reply, ctypes.POINTER(probe._ICMP_ECHO_REPLY)).contents
            out.Address = self.address
            out.Status = self.status
            out.RoundTripTime = self.rtt
        return self.count


@contextlib.contextmanager
def _fake_icmp(**kwargs):
    """Point probe.send_echo at a _FakeIcmp and make it believe it is on Windows."""
    fake = _FakeIcmp(**kwargs)
    saved = (probe.IS_WINDOWS, probe._icmp, getattr(probe._tls, "handle", None))
    had_gle = hasattr(ctypes, "get_last_error")  # Windows-only in CPython
    saved_gle = getattr(ctypes, "get_last_error", None)
    probe.IS_WINDOWS = True
    probe._icmp = fake
    probe._tls.handle = None
    ctypes.get_last_error = lambda: fake.last_error
    try:
        yield fake
    finally:
        probe.IS_WINDOWS, probe._icmp, probe._tls.handle = saved
        if had_gle:
            ctypes.get_last_error = saved_gle
        else:
            del ctypes.get_last_error


def test_probe_imports_on_any_platform():
    from . import probe
    assert hasattr(probe, "send_echo")
    assert hasattr(probe, "preflight")
    assert isinstance(probe.IS_WINDOWS, bool)


def test_probe_preflight_raises_off_windows():
    from . import probe
    if probe.IS_WINDOWS:
        return  # on Windows preflight is expected to succeed
    try:
        probe.preflight()
    except probe.ProbeUnavailable as exc:
        assert "Windows" in str(exc), str(exc)
    else:
        raise AssertionError("preflight() should raise ProbeUnavailable off Windows")


def test_probe_result_shape():
    from .probe import ProbeResult
    r = ProbeResult(status=11013, rtt_ms=4.5, from_ip="10.0.0.1", reached=False)
    assert r.rtt_ms == 4.5
    assert r.from_ip == "10.0.0.1"
    assert r.reached is False


def test_to_ip_reverses_network_byte_order():
    assert probe._to_ip(0) is None, "an untouched Address field must not become 0.0.0.0"
    # Asymmetric addresses: a big-endian unpack would yield 1.0.0.10 / 200.1.128.255.
    assert probe._to_ip(_addr("10.0.0.1")) == "10.0.0.1"
    assert probe._to_ip(_addr("255.128.1.200")) == "255.128.1.200"
    assert probe._to_ip(int.from_bytes(b"\xff\x80\x01\xc8", "little")) == "255.128.1.200"


def test_send_echo_ttl_expired_reports_the_router():
    with _fake_icmp(count=1, status=probe.IP_TTL_EXPIRED_TRANSIT, rtt=7,
                    address=_addr("10.0.0.1")):
        r = probe.send_echo("8.8.8.8", 3, 1000, 32)
    assert r.status == probe.IP_TTL_EXPIRED_TRANSIT, r
    assert r.from_ip == "10.0.0.1", r
    assert r.rtt_ms == 7.0, r
    assert r.reached is False, r


def test_send_echo_ttl_expiry_carried_only_by_last_error():
    # Some Windows builds return zero replies and leave the status in GetLastError,
    # while still filling in the address.
    with _fake_icmp(count=0, last_error=probe.IP_TTL_EXPIRED_TRANSIT, rtt=3,
                    address=_addr("192.168.1.1")):
        r = probe.send_echo("8.8.8.8", 1, 1000, 32)
    assert r.from_ip == "192.168.1.1", r
    assert r.rtt_ms == 3.0, r
    assert r.reached is False, r


def test_send_echo_destination_reply_is_reached():
    with _fake_icmp(count=1, status=probe.IP_SUCCESS, rtt=12, address=_addr("8.8.8.8")):
        r = probe.send_echo("8.8.8.8", 30, 1000, 32)
    assert r.reached is True, r
    assert r.from_ip == "8.8.8.8", r
    assert r.rtt_ms == 12.0, r


def test_send_echo_destination_unreachable_is_a_responder_with_a_reason():
    # A Destination Unreachable is a *responding* hop, not a "reached" verdict: the
    # probe reports reached=False and a reason, and the engine decides whether the
    # responder is the target by comparing its address. One case per code.
    reasons = {
        probe.IP_DEST_NET_UNREACHABLE: "no route",
        probe.IP_DEST_HOST_UNREACHABLE: "host unreachable",
        probe.IP_DEST_PROT_UNREACHABLE: "protocol unreachable",
        probe.IP_DEST_PORT_UNREACHABLE: "port unreachable",
    }
    for status, reason in reasons.items():
        with _fake_icmp(count=1, status=status, rtt=9, address=_addr("8.8.8.8")):
            r = probe.send_echo("8.8.8.8", 30, 1000, 32)
        assert r.reached is False, (status, r)
        assert r.from_ip == "8.8.8.8", (status, r)
        assert r.rtt_ms == 9.0, (status, r)
        assert r.reason == reason, (status, r)


def test_send_echo_unreachable_without_address_is_loss():
    # No responder address means nothing to latch on; treat it as a lost packet
    # rather than a phantom final hop.
    with _fake_icmp(count=0, last_error=probe.IP_DEST_HOST_UNREACHABLE):
        r = probe.send_echo("8.8.8.8", 5, 1000, 32)
    assert r.reached is False, r
    assert r.from_ip is None, r
    assert r.rtt_ms is None, r


def test_send_echo_success_without_address_falls_back_to_dest():
    # A genuine echo reply always carries the responder address, but guard the
    # zeroed-buffer corner: a success with no Address still reports the target IP
    # (from_ip or dest_ip), so Go's classify() dest fallback stays at parity.
    with _fake_icmp(count=1, status=probe.IP_SUCCESS, rtt=5, address=0):
        r = probe.send_echo("8.8.8.8", 30, 1000, 32)
    assert r.reached is True, r
    assert r.from_ip == "8.8.8.8", r
    assert r.rtt_ms == 5.0, r


def test_send_echo_timeout_reports_nothing():
    with _fake_icmp(count=0, last_error=probe.IP_REQ_TIMED_OUT):
        r = probe.send_echo("8.8.8.8", 5, 1000, 32)
    assert r.status == probe.IP_REQ_TIMED_OUT, r
    assert r.rtt_ms is None, r
    assert r.from_ip is None, r
    assert r.reached is False, r


def test_send_echo_zero_replies_with_zero_error_is_not_success():
    # Zero replies cannot be a hit. If GetLastError() is 0 anyway, reading that as
    # IP_SUCCESS would return reached=True with the destination's own IP out of the
    # zeroed buffer, and the engine would latch _final_ttl on a phantom hop.
    with _fake_icmp(count=0, last_error=probe.IP_SUCCESS):
        r = probe.send_echo("8.8.8.8", 4, 1000, 32)
    assert r.reached is False, r
    assert r.from_ip is None, r
    assert r.rtt_ms is None, r
    assert r.status == probe.IP_REQ_TIMED_OUT, r


def test_send_echo_marshals_call_arguments():
    with _fake_icmp(count=0, last_error=probe.IP_REQ_TIMED_OUT) as fake:
        probe.send_echo("203.0.113.9", 7, 250, 48)
    call, = fake.calls
    assert call["handle"] == 0x1234, call
    assert call["dest"] == _addr("203.0.113.9"), call
    assert call["ttl"] == 7, call
    assert call["size"] == 48, call
    assert call["timeout"] == 250, call
    assert call["payload"] == b"a" * 48, call  # 0x61 == b"a"
    assert call["reply_size"] >= ctypes.sizeof(probe._ICMP_ECHO_REPLY) + 48, call


def test_dest_result_shape():
    from .probe import DestResult
    r = DestResult(ok=True, rtt_ms=1.5, note="tcp :443 open")
    assert r.ok is True and r.rtt_ms == 1.5 and r.note == "tcp :443 open"


def test_classify_dest_tcp_open_closed_filtered():
    from .probe import _classify_dest
    open_ = _classify_dest("tcp", 443, refused=False, timed_out=False, got_data=False)
    assert open_.ok is True and open_.note == "tcp :443 open", open_
    closed = _classify_dest("tcp", 443, refused=True, timed_out=False, got_data=False)
    assert closed.ok is True and closed.note == "tcp :443 closed", closed
    filtered = _classify_dest("tcp", 80, refused=False, timed_out=True, got_data=False)
    assert filtered.ok is False and filtered.note == "tcp :80 filtered", filtered


def test_classify_dest_udp_open_closed_no_response():
    from .probe import _classify_dest
    open_ = _classify_dest("udp", 53, refused=False, timed_out=False, got_data=True)
    assert open_.ok is True and open_.note == "udp :53 open", open_
    closed = _classify_dest("udp", 53, refused=True, timed_out=False, got_data=False)
    assert closed.ok is True and closed.note == "udp :53 closed", closed
    silent = _classify_dest("udp", 53, refused=False, timed_out=True, got_data=False)
    assert silent.ok is False and silent.note == "udp :53 no response", silent


def test_probe_dest_tcp_open_against_a_local_listener():
    # Exercises the real socket path: a listening localhost port reads as open with a
    # measured rtt. The classifier tests cover the branch logic off-network.
    import threading

    from .probe import probe_dest
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def accept():
        try:
            conn, _ = srv.accept()
            conn.close()
        except OSError:
            pass

    threading.Thread(target=accept, daemon=True).start()
    try:
        r = probe_dest("127.0.0.1", port, "tcp", 1000)
    finally:
        srv.close()
    assert r.ok is True and r.note == f"tcp :{port} open", (r.ok, r.note)
    assert r.rtt_ms is not None and r.rtt_ms >= 0, r.rtt_ms


def test_probe_dest_tcp_refused_port_reads_as_closed():
    # A port we bound then closed has nothing listening: connect is refused (the host is
    # up), which is "closed", not a timed-out "filtered".
    from .probe import probe_dest
    tmp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tmp.bind(("127.0.0.1", 0))
    port = tmp.getsockname()[1]
    tmp.close()
    r = probe_dest("127.0.0.1", port, "tcp", 1000)
    assert r.ok is True, r
    assert r.note == f"tcp :{port} closed", r.note
    assert r.rtt_ms is not None, r.rtt_ms


def _patch_sock(cls):
    """Swap probe's socket class for a fake, restoring it after."""
    import contextlib

    @contextlib.contextmanager
    def ctx():
        saved = probe.socket.socket
        probe.socket.socket = cls
        try:
            yield
        finally:
            probe.socket.socket = saved
    return ctx()


def test_probe_dest_udp_reset_is_closed():
    # A closed UDP port's ICMP unreachable surfaces as ConnectionResetError on recv
    # on Windows (the deploy target), not ConnectionRefusedError; still "closed".
    class _Sock:
        def __init__(self, *a): pass
        def settimeout(self, t): pass
        def connect(self, addr): pass
        def send(self, data): return len(data)
        def recv(self, n): raise ConnectionResetError(104, "reset")
        def close(self): pass
    with _patch_sock(_Sock):
        r = probe.probe_dest("1.2.3.4", 53, "udp", 100)
    assert r.ok is True, r
    assert r.note == "udp :53 closed", r
    assert r.rtt_ms is not None, r


def test_probe_dest_tcp_reset_is_filtered():
    # A TCP reset is not a clean "closed" (that is ConnectionRefusedError): filtered.
    class _Sock:
        def __init__(self, *a): pass
        def settimeout(self, t): pass
        def connect(self, addr): raise ConnectionResetError(104, "reset")
        def close(self): pass
    with _patch_sock(_Sock):
        r = probe.probe_dest("1.2.3.4", 443, "tcp", 100)
    assert r.ok is False, r
    assert r.note == "tcp :443 filtered", r


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
