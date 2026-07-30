"""Non-GUI tests for XtreMTR. Run: python3 -m xtremtr.test_engine [name-filter]"""

import sys
import tempfile
import time
import traceback
from pathlib import Path

from .settings import CLAMPS, FORMATS, LAYOUTS, Settings


def run_tests(namespace, argv):
    """Run every test_* callable in `namespace`. Optional argv[1] filters by substring."""
    tests = [(n, f) for n, f in sorted(namespace.items())
             if n.startswith("test_") and callable(f)]
    if len(argv) > 1:
        tests = [(n, f) for n, f in tests if argv[1] in n]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


def test_settings_defaults_when_file_absent():
    with tempfile.TemporaryDirectory() as d:
        s = Settings.load(Path(d) / "nope.ini")
    assert s.interval == 1.0, s.interval
    assert s.max_hops == 30, s.max_hops
    assert s.packet_size == 64, s.packet_size
    assert s.timeout_ms == 1000, s.timeout_ms
    assert s.resolve_dns is True
    assert s.protocol == "icmp", s.protocol
    assert s.port == 443, s.port
    assert s.theme == "adwaita-dark", s.theme
    assert s.layout == "full-bleed", s.layout
    assert s.default_format == "csv", s.default_format


def test_settings_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        s = Settings.load(p)
        s.interval = 0.25
        s.theme = "nord"
        s.layout = "boxed-card"
        s.resolve_dns = False
        s.save(p)
        again = Settings.load(p)
    assert again.interval == 0.25, again.interval
    assert again.theme == "nord", again.theme
    assert again.layout == "boxed-card", again.layout
    assert again.resolve_dns is False


def test_settings_clamps_out_of_range_values():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text(
            "[probe]\ninterval = 99.0\nmax_hops = 0\npacket_size = 999999\ntimeout_ms = 1\n"
        )
        s = Settings.load(p)
    assert s.interval == CLAMPS["interval"][1], s.interval
    assert s.max_hops == CLAMPS["max_hops"][0], s.max_hops
    assert s.packet_size == CLAMPS["packet_size"][1], s.packet_size
    assert s.timeout_ms == CLAMPS["timeout_ms"][0], s.timeout_ms


def test_settings_falls_back_on_garbage_values():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text("[probe]\ninterval = banana\n[appearance]\nlayout = spiral\n")
        s = Settings.load(p)
    assert s.interval == 1.0, s.interval
    assert s.layout == "full-bleed", s.layout


def test_settings_survives_corrupt_file():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text("this is not ini at all ][")
        s = Settings.load(p)
    assert s.interval == 1.0
    assert s.theme == "adwaita-dark"


def test_settings_survives_a_percent_sign_in_any_value():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text(
            "[appearance]\ntheme = 100%-dark\n[window]\ngeometry = 80%x60%\n"
            "[probe]\ninterval = 50%\n"
        )
        s = Settings.load(p)
    assert s.theme == "100%-dark", s.theme
    assert s.geometry == "80%x60%", s.geometry
    assert s.interval == 1.0, s.interval


def test_settings_saves_a_percent_sign_and_reads_it_back():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        s = Settings.load(p)
        s.geometry = "AAAA%BBBB"
        s.save(p)
        assert Settings.load(p).geometry == "AAAA%BBBB"


def test_settings_roundtrips_every_field():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        s = Settings.load(p)
        s.interval, s.max_hops, s.packet_size, s.timeout_ms = 1.5, 42, 512, 2500
        s.resolve_dns, s.theme, s.layout = False, "dracula", "sidebar"
        s.default_format, s.geometry = "json", "Z2VvbQ=="
        s.protocol, s.port = "udp", 8443
        s.save(p)
        got = Settings.load(p)
    for field in ("interval", "max_hops", "packet_size", "timeout_ms",
                  "resolve_dns", "theme", "layout", "default_format", "geometry",
                  "protocol", "port"):
        assert getattr(got, field) == getattr(s, field), field


def test_settings_protocol_falls_back_on_junk():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text("[probe]\nprotocol = smoke-signal\n")
        assert Settings.load(p).protocol == "icmp", Settings.load(p).protocol
        p.write_text("[probe]\nprotocol = TCP\n")   # case-insensitive, valid
        assert Settings.load(p).protocol == "tcp"


def test_settings_port_clamps_to_the_valid_range():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "settings.ini"
        p.write_text("[probe]\nport = 999999\n")
        assert Settings.load(p).port == 65535, Settings.load(p).port
        p.write_text("[probe]\nport = 0\n")            # 0 == unset -> the default 443
        assert Settings.load(p).port == 443, Settings.load(p).port
        p.write_text("[probe]\nport = banana\n")     # garbage -> default
        assert Settings.load(p).port == 443, Settings.load(p).port


def test_settings_save_survives_an_unwritable_path():
    # A regular file where save() expects a directory: mkdir raises
    # NotADirectoryError (an OSError) even for root, unlike a chmod'd
    # directory, which root writes to regardless.
    with tempfile.TemporaryDirectory() as d:
        blocker = Path(d) / "not-a-dir"
        blocker.write_text("i am a file")
        target = blocker / "settings.ini"
        Settings().save(target)  # must not raise
        assert not target.exists()
        assert blocker.read_text() == "i am a file"


def test_settings_share_the_folder_the_app_reads_its_data_from():
    # One folder: settings.ini lands where style.qss and themes/ already live, not in
    # a per-user directory somewhere else on the disk.
    from . import theme as theme_module
    from .settings import settings_path
    folder = settings_path().parent
    assert (folder / "style.qss").is_file(), folder
    assert theme_module._BUNDLED == folder / "themes", theme_module._BUNDLED


def test_layout_and_format_keys_are_stable():
    assert LAYOUTS == ("full-bleed", "boxed-card", "sidebar"), LAYOUTS
    assert FORMATS == ("csv", "html", "json", "text"), FORMATS


def test_hopstats_starts_empty():
    from .engine import HopStats
    h = HopStats(ttl=1)
    assert h.sent == 0 and h.recv == 0
    assert h.loss_pct == 0.0
    assert h.avg is None
    assert h.label == "???"


def test_hopstats_records_a_reply():
    from .engine import HopStats
    h = HopStats(ttl=1)
    h.record(5.0, "10.0.0.1")
    assert h.sent == 1 and h.recv == 1
    assert h.ip == "10.0.0.1"
    assert h.last == 5.0 and h.best == 5.0 and h.worst == 5.0
    assert h.avg == 5.0
    assert h.loss_pct == 0.0
    assert h.label == "10.0.0.1"


def test_hopstats_math_with_losses_interleaved():
    from .engine import HopStats
    h = HopStats(ttl=3)
    for rtt in [10.0, None, 20.0, None, 30.0]:
        h.record(rtt, "10.0.0.3" if rtt is not None else None)
    assert h.sent == 5, h.sent
    assert h.recv == 3, h.recv
    assert abs(h.loss_pct - 40.0) < 1e-9, h.loss_pct
    assert h.avg == 20.0, h.avg      # mean of replies only, not of sends
    assert h.best == 10.0, h.best
    assert h.worst == 30.0, h.worst
    assert h.last == 30.0, h.last    # last successful reply, unchanged by a later loss


def test_hopstats_last_survives_a_trailing_loss():
    from .engine import HopStats
    h = HopStats(ttl=2)
    h.record(7.0, "10.0.0.2")
    h.record(None, None)
    assert h.last == 7.0
    assert h.sent == 2 and h.recv == 1
    assert h.loss_pct == 50.0


def test_hopstats_total_loss():
    from .engine import HopStats
    h = HopStats(ttl=9)
    for _ in range(4):
        h.record(None, None)
    assert h.loss_pct == 100.0
    assert h.avg is None and h.best is None and h.worst is None
    assert h.label == "???"


def test_hopstats_label_prefers_hostname():
    from .engine import HopStats
    h = HopStats(ttl=1)
    h.record(1.0, "8.8.8.8")
    h.host = "dns.google"
    assert h.label == "dns.google"


def test_hopstats_ip_change_is_recorded():
    from .engine import HopStats
    h = HopStats(ttl=4)
    h.record(1.0, "10.0.0.4")
    h.host = "first.example.net"       # a resolved name for the OLD address
    h.record(1.0, "10.0.0.5")          # load balancer flipped us to another router
    assert h.ip == "10.0.0.5"
    assert h.host is None              # stale hostname must be dropped with the address


def _feed(hop, losses):
    """One probe per flag: True is a lost packet, False a 5 ms reply."""
    for lost in losses:
        hop.record(None if lost else 5.0, None if lost else "10.0.0.1")


def _losses(rng, pct, count):
    """`count` probe outcomes at a steady `pct` loss rate."""
    return [rng.random() * 100.0 < pct for _ in range(count)]


def test_hopstats_trend_is_flat_on_a_brand_new_hop():
    from .engine import HopStats
    h = HopStats(ttl=1)
    assert h.loss_trend == 0, "nothing recorded at all"
    _feed(h, [False])
    assert h.loss_trend == 0, "one probe is not a trend"
    _feed(h, [True, True])
    assert h.loss_trend == 0, "three probes are still not a trend"
    # Positive control: two losses after a single reply prove nothing, but five
    # replies followed by five losses do. Without this the test also passes
    # against a detector that is wired to return 0 and nothing else.
    control = HopStats(ttl=1)
    _feed(control, [False] * 5 + [True] * 5)
    assert control.loss_trend == 1, control.loss_trend


def test_hopstats_trend_rises_within_a_few_probes_when_loss_starts():
    from .engine import HopStats
    h = HopStats(ttl=1)
    _feed(h, [False] * 40)
    assert h.loss_trend == 0, "a clean hop is not trending"
    _feed(h, [True] * 5)          # five seconds at the default 1.0 s interval
    assert h.loss_trend == 1, h.loss_trend


def test_hopstats_trend_falls_within_a_few_probes_when_loss_clears():
    from .engine import HopStats
    h = HopStats(ttl=1)
    _feed(h, [True] * 40)
    assert h.loss_trend == 0, "a dead hop is not trending"
    _feed(h, [False] * 5)
    assert h.loss_trend == -1, h.loss_trend


def test_hopstats_trend_settles_once_the_new_rate_holds():
    """A triangle that never goes away is a decoration, not an indicator."""
    from .engine import HopStats
    h = HopStats(ttl=1)
    _feed(h, [False] * 40 + [True] * 5)
    assert h.loss_trend == 1, "nothing to settle from"
    _feed(h, [True] * 200)
    assert h.loss_trend == 0, h.loss_trend


def test_hopstats_trend_follows_the_displayed_figure():
    """The contract, stated directly: at every sample the arrow agrees with which way
    the Loss% figure has actually moved since the previous sample. Reported from
    Windows as "i see the color of the loss changing but i dont see the arrow at all"
    - the old design answered a different question, whether the underlying rate had
    changed, and stayed silent on a figure that was visibly moving."""
    import random
    from .engine import TREND_EVERY, HopStats
    rng = random.Random(7)
    for pct in (5, 20, 50, 80):
        h = HopStats(ttl=1)
        reference = h.loss_pct
        for probe, lost in enumerate(_losses(rng, pct, 400), start=1):
            _feed(h, [lost])
            if probe % TREND_EVERY:
                continue
            moved = h.loss_pct - reference
            if h.loss_trend:
                assert (h.loss_trend > 0) == (moved > 0), (pct, probe, moved, h.loss_trend)
            reference = h.loss_pct


def test_hopstats_trend_is_flat_while_the_figure_is_not_moving():
    from .engine import HopStats
    clean = HopStats(ttl=1)
    seen = set()
    for _ in range(300):
        _feed(clean, [False])
        seen.add(clean.loss_trend)
    assert seen == {0}, seen        # 0.0% forever: nothing to point at

    dark = HopStats(ttl=2)          # climbs to 100.0 once, then is pinned there
    _feed(dark, [True] * 300)
    assert dark.loss_trend == 0, dark.loss_trend
    # Positive control, so a detector stubbed to return 0 cannot pass this file.
    recovering = HopStats(ttl=3)
    _feed(recovering, [True] * 20 + [False] * 10)
    assert recovering.loss_trend == -1, recovering.loss_trend


def test_hopstats_trend_reacts_within_one_sample_window():
    """The first seconds of a trace are exactly when someone is watching."""
    from .engine import TREND_EVERY, HopStats
    for before, after, want in ((False, True, 1), (True, False, -1)):
        h = HopStats(ttl=1)
        _feed(h, [before] * 20)
        at = None
        for probe in range(1, TREND_EVERY + 2):
            _feed(h, [after])
            if h.loss_trend and at is None:
                at = probe
        assert at is not None, f"{want}: no arrow within {TREND_EVERY + 1} probes"
        assert h.loss_trend == want, (want, h.loss_trend)


def test_hopstats_trend_sees_a_30_point_recovery_as_readily_as_the_decline():
    """The mirror image of a hop going bad is a hop getting better, and it has
    to be as visible: a clean recovery tail carries no noise to help it along."""
    import random
    from statistics import median

    from .engine import HopStats

    def latency(before, after, want, seed):
        rng = random.Random(seed)
        h = HopStats(ttl=1)
        _feed(h, _losses(rng, before, 50))
        for probe in range(30):
            _feed(h, _losses(rng, after, 1))
            if h.loss_trend == want:
                return probe + 1
        return None

    worse = [latency(0, 30, 1, s) for s in range(20)]
    better = [latency(30, 0, -1, s) for s in range(20)]
    seen = sum(x is not None for x in worse), sum(x is not None for x in better)
    assert seen[0] >= 18 and seen[1] >= 18, seen
    slower = median([x for x in better if x]) / median([x for x in worse if x])
    assert slower <= 2.0, slower


def _wait_until(predicate, timeout=5.0):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _fake_topology():
    """A deterministic 4-hop path to 9.9.9.9 where hop 3 never answers."""
    from .probe import IP_REQ_TIMED_OUT, IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, ProbeResult

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, "192.168.1.1", False)
        if ttl == 2:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 8.0, "10.0.0.1", False)
        if ttl == 3:
            return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)
        if ttl == 4:
            return ProbeResult(IP_SUCCESS, 14.0, dest_ip, True)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    return probe_fn


def _engine(probe_fn=None, resolve_fn=None, dest_probe_fn=None):
    from .engine import TraceEngine
    return TraceEngine(
        probe_fn=probe_fn or _fake_topology(),
        resolve_fn=resolve_fn or (lambda ip: None),
        lookup_fn=lambda host: "9.9.9.9",
        preflight_fn=lambda: None,  # real preflight() requires Windows; fake it out here
        dest_probe_fn=dest_probe_fn,  # None -> real probe_dest, only used in tcp/udp mode
    )


def _fake_dest(note="tcp :443 open", ok=True, rtt=3.0):
    """A stand-in dest probe that never touches the network."""
    from .probe import DestResult

    def fn(target, port, proto, timeout_ms):
        return DestResult(ok, rtt if ok else None, note)

    return fn


def _fast_settings(**kw):
    from .settings import Settings
    s = Settings(interval=0.1, max_hops=8, timeout_ms=100, resolve_dns=False)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_engine_trims_rows_at_the_destination():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    assert eng.start("target.test", _fast_settings()) is True
    try:
        # hop 3 must have been *probed*, not merely be visible: an unprobed hop
        # reports 0.0% loss, so the row count alone would not entail the assertion below.
        assert _wait_until(lambda: len(eng.hops()) == 4 and eng.hops()[2].sent > 0), \
            [(h.ttl, h.sent) for h in eng.hops()]
        hops = eng.hops()
        assert hops[0].ip == "192.168.1.1", hops[0].ip
        assert hops[1].ip == "10.0.0.1", hops[1].ip
        assert hops[2].ip is None and hops[2].loss_pct == 100.0
        assert hops[3].ip == "9.9.9.9", hops[3].ip
    finally:
        eng.stop()
    assert eng.is_running() is False


def test_engine_keeps_probing_until_stopped():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.hops() and eng.hops()[0].sent >= 3), "no repeat probes"
        assert eng.total_sent() >= 3
    finally:
        eng.stop()


def test_engine_reports_unresolvable_target():
    from PySide6.QtCore import QCoreApplication
    from .engine import TraceEngine
    QCoreApplication.instance() or QCoreApplication([])
    import socket

    def boom(host):
        raise socket.gaierror("nope")

    eng = TraceEngine(probe_fn=_fake_topology(), resolve_fn=lambda ip: None, lookup_fn=boom,
                      preflight_fn=lambda: None)  # real preflight() requires Windows
    seen = []
    eng.error.connect(seen.append)
    assert eng.start("nosuchhost.invalid", _fast_settings()) is False
    assert seen and "nosuchhost.invalid" in seen[0], seen


def test_engine_reports_probe_unavailable():
    from PySide6.QtCore import QCoreApplication
    from .engine import TraceEngine
    from .probe import ProbeUnavailable
    QCoreApplication.instance() or QCoreApplication([])

    def unavailable(*a, **kw):
        raise ProbeUnavailable("needs Windows")

    eng = TraceEngine(probe_fn=_fake_topology(), resolve_fn=lambda ip: None,
                      lookup_fn=lambda h: "9.9.9.9", preflight_fn=unavailable)
    seen = []
    eng.error.connect(seen.append)
    assert eng.start("target.test", _fast_settings()) is False
    assert seen and "needs Windows" in seen[0], seen


def test_engine_resolves_hostnames_when_enabled():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    names = {"192.168.1.1": "router.lan", "9.9.9.9": "dns.quad9.net"}
    eng = _engine(resolve_fn=lambda ip: names.get(ip))
    eng.start("target.test", _fast_settings(resolve_dns=True))
    try:
        assert _wait_until(lambda: any(h.host == "router.lan" for h in eng.hops())), \
            [(h.ttl, h.host) for h in eng.hops()]
    finally:
        eng.stop()


def test_engine_skips_resolution_when_disabled():
    import time
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    calls = []

    def spy(ip):
        calls.append(ip)
        return "should-not-appear"

    eng = _engine(resolve_fn=spy)
    eng.start("target.test", _fast_settings(resolve_dns=False))
    try:
        time.sleep(0.5)
        assert calls == [], calls
        assert all(h.host is None for h in eng.hops())
    finally:
        eng.stop()


def test_engine_survives_a_probe_that_raises():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])

    def flaky(dest_ip, ttl, timeout_ms, size):
        raise OSError("transient")

    eng = _engine(probe_fn=flaky)
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.hops() and eng.hops()[0].sent >= 2), "worker died"
        assert eng.hops()[0].loss_pct == 100.0
    finally:
        eng.stop()


def test_engine_start_is_idempotent():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    assert eng.start("target.test", _fast_settings()) is True
    assert eng.start("target.test", _fast_settings()) is False  # already running
    eng.stop()


def test_engine_emits_running_then_idle():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    seen = []
    eng.status_changed.connect(seen.append)
    eng.start("target.test", _fast_settings())
    assert seen == ["running"], seen
    eng.stop()
    assert seen == ["running", "idle"], seen
    eng.stop()  # already idle: no second "idle"
    assert seen == ["running", "idle"], seen


def test_engine_snapshots_settings_at_start():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    s = _fast_settings(interval=0.1)
    eng.start("target.test", s)
    try:
        # The caller keeps its Settings object and edits it mid-run: the running
        # trace must be unaffected, i.e. it keeps probing every 0.1s, not every 5s.
        s.interval = 5.0
        s.max_hops = 64
        assert eng._settings is not s
        assert eng._settings.interval == 0.1, eng._settings.interval
        assert _wait_until(lambda: eng.hops() and eng.hops()[0].sent >= 4, timeout=2.0), \
            eng.hops()[0].sent if eng.hops() else "no rows"
    finally:
        eng.stop()


def test_engine_ignores_a_straggler_from_the_previous_run():
    """A probe still in flight when stop() gives up must not write into the next run."""
    import threading
    import time

    from PySide6.QtCore import QCoreApplication

    from .probe import IP_REQ_TIMED_OUT, IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    run = [1]
    in_probe = threading.Event()      # run 1's ttl-1 worker is inside the probe
    straggler_gate = threading.Event()  # ... and stays there until the test says so
    freeze = threading.Event()        # run 2: stop publishing, so state stops moving
    run2_gate = threading.Event()

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if run[0] == 1:
            if ttl == 1:
                in_probe.set()
                straggler_gate.wait(20.0)  # outlives stop()'s grace period
                # "we reached the destination at ttl 1" - poison for the next run
                return ProbeResult(IP_SUCCESS, 1.0, dest_ip, True)
            time.sleep(0.02)
            return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)
        if freeze.is_set():
            run2_gate.wait(20.0)
            return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)
        return _fake_topology()(dest_ip, ttl, timeout_ms, size)

    eng = _engine(probe_fn=probe_fn)
    try:
        assert eng.start("target.test", _fast_settings()) is True
        assert in_probe.wait(5.0), "run 1 never entered the blocking probe"
        eng.stop()  # abandons the ttl-1 worker

        run[0] = 2
        assert eng.start("target.test", _fast_settings()) is True
        assert _wait_until(lambda: len(eng.hops()) == 4 and eng.hops()[0].sent > 0), \
            [(h.ttl, h.sent) for h in eng.hops()]
        freeze.set()
        time.sleep(0.4)  # let every run-2 worker settle inside the frozen probe
        before = [(h.ttl, h.ip, h.sent) for h in eng.hops()]

        straggler_gate.set()  # the abandoned worker wakes up
        time.sleep(0.5)

        after = [(h.ttl, h.ip, h.sent) for h in eng.hops()]
        assert after == before, (before, after)
        assert eng._final_ttl == 4, eng._final_ttl
    finally:
        straggler_gate.set()
        eng.stop()
        run2_gate.set()


def test_engine_stop_joins_on_one_shared_deadline():
    """stop() must cost one grace period, not one per hop thread."""
    import threading
    import time

    from PySide6.QtCore import QCoreApplication

    from .probe import IP_REQ_TIMED_OUT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    gate = threading.Event()

    def wedged(dest_ip, ttl, timeout_ms, size):
        gate.wait(20.0)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    eng = _engine(probe_fn=wedged)
    settings = _fast_settings(max_hops=8, timeout_ms=100)  # grace = 0.6s per thread
    eng.start("target.test", settings)
    try:
        time.sleep(0.3)  # every worker is now wedged inside the probe
        t0 = time.monotonic()
        eng.stop()
        elapsed = time.monotonic() - t0
    finally:
        gate.set()
    # One deadline is ~0.6s; one join per thread would be ~4.8s. Bound generously.
    assert elapsed < 2.0, elapsed


def test_engine_regrows_rows_when_the_route_lengthens():
    from PySide6.QtCore import QCoreApplication

    from .probe import IP_REQ_TIMED_OUT, IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    dest_ttl = [3]

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        d = dest_ttl[0]
        if ttl < d:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0 * ttl, f"10.0.0.{ttl}", False)
        if ttl == d:
            return ProbeResult(IP_SUCCESS, 9.0, dest_ip, True)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    eng = _engine(probe_fn=probe_fn)
    eng.start("target.test", _fast_settings(max_hops=8))
    try:
        # narrowing: 8 hop threads, but only 3 rows are shown
        assert _wait_until(lambda: len(eng.hops()) == 3), [h.ttl for h in eng.hops()]
        assert eng.hops()[2].ip == "9.9.9.9", eng.hops()[2].ip

        dest_ttl[0] = 6  # the route lengthened mid-session
        # recv>0 on the last row, not just len==6: while _final_ttl is unlatched, hops()
        # appends the ttl==0 "no response" placeholder, which is also 6 rows but has no
        # replies. Waiting for a real reply at the tail rules that transient out.
        assert _wait_until(lambda: len(eng.hops()) == 6 and eng.hops()[5].recv > 0,
                           timeout=10.0), [h.ttl for h in eng.hops()]
        hops = eng.hops()
        assert hops[2].ip == "10.0.0.3", hops[2].ip  # ex-destination, now a transit hop
        assert hops[5].ip == "9.9.9.9", hops[5].ip
        assert hops[5].recv > 0, hops[5].recv
    finally:
        eng.stop()


def test_engine_unreachable_latches_and_stops():
    """A router answering "host unreachable" (an ICMP Destination Unreachable, from a
    mid-path address) ends the trace like traceroute does: latch the final hop and park
    every worker above it. Otherwise each higher TTL keeps hitting the same responder and
    the table fills with duplicate rows (the reported bug)."""
    from PySide6.QtCore import QCoreApplication

    from .probe import IP_DEST_HOST_UNREACHABLE, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:  # a normal transit hop
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, "10.0.0.1", False)
        # every ttl >= 2 hits the same last-hop router, which says "host unreachable"
        return ProbeResult(IP_DEST_HOST_UNREACHABLE, 5.0, "10.0.0.2", False,
                           "host unreachable")

    eng = _engine(probe_fn=probe_fn)
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng._final_ttl == 2), eng._final_ttl
        hops = eng.hops()
        # Trace stops at the unreachable hop — no duplicate rows for ttl 3+.
        assert [h.ttl for h in hops] == [1, 2], [h.ttl for h in hops]
        assert hops[1].note == "host unreachable", hops[1].note
        assert hops[1].ip == "10.0.0.2", hops[1].ip
    finally:
        eng.stop()


def test_engine_unreachable_from_the_target_latches_the_final_hop():
    """The same Destination Unreachable, but from the target's own address, IS the end
    of the trace: latch there and carry the reason on the final row."""
    from PySide6.QtCore import QCoreApplication

    from .probe import (
        IP_DEST_PORT_UNREACHABLE, IP_REQ_TIMED_OUT, IP_TTL_EXPIRED_TRANSIT, ProbeResult)
    QCoreApplication.instance() or QCoreApplication([])

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, "10.0.0.1", False)
        if ttl == 2:  # dest_ip == 9.9.9.9: the target itself replies unreachable
            return ProbeResult(IP_DEST_PORT_UNREACHABLE, 4.0, dest_ip, False,
                               "port unreachable")
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    eng = _engine(probe_fn=probe_fn)
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng._final_ttl == 2), eng._final_ttl
        hops = eng.hops()
        assert [h.ttl for h in hops] == [1, 2], [h.ttl for h in hops]  # no placeholder
        assert hops[1].ip == "9.9.9.9", hops[1].ip
        assert hops[1].note == "port unreachable", hops[1].note
    finally:
        eng.stop()


def test_engine_appends_one_no_response_placeholder_until_the_target_answers():
    """A target that never replies still gets exactly one row - a ttl==0 "no response"
    placeholder after the last answering hop - and that row disappears the moment the
    target finally answers."""
    from PySide6.QtCore import QCoreApplication

    from .probe import IP_REQ_TIMED_OUT, IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    reachable = [False]

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, "10.0.0.1", False)
        if ttl == 2 and reachable[0]:
            return ProbeResult(IP_SUCCESS, 5.0, dest_ip, True)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    eng = _engine(probe_fn=probe_fn)
    eng.start("target.test", _fast_settings())
    try:
        def placeholder_shown():
            hops = eng.hops()
            return hops and hops[0].ip == "10.0.0.1" and hops[-1].ttl == 0
        assert _wait_until(placeholder_shown), [(h.ttl, h.note) for h in eng.hops()]
        hops = eng.hops()
        assert sum(1 for h in hops if h.ttl == 0) == 1, [h.ttl for h in hops]
        tail = hops[-1]
        assert tail.ip == "9.9.9.9" and tail.note == "no response", (tail.ip, tail.note)

        reachable[0] = True  # the target starts answering
        assert _wait_until(lambda: eng._final_ttl == 2
                           and all(h.ttl != 0 for h in eng.hops())), \
            [h.ttl for h in eng.hops()]
        assert not any(h.ttl == 0 for h in eng.hops()), [h.ttl for h in eng.hops()]
    finally:
        eng.stop()


def test_engine_keeps_a_hostname_across_a_flap():
    """A hop bouncing between two known addresses must keep showing a hostname."""
    import threading

    from PySide6.QtCore import QCoreApplication

    from .probe import IP_REQ_TIMED_OUT, IP_SUCCESS, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    names = {"10.0.0.1": "odd.example.net", "10.0.0.2": "even.example.net"}
    calls = []
    frozen = threading.Event()
    gate = threading.Event()

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:
            n = len(calls)
            calls.append(n)
            if n >= 5:
                frozen.set()   # freeze after 5 published probes so the check is stable
                gate.wait(20.0)
            ip = "10.0.0.1" if n % 2 == 0 else "10.0.0.2"
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, ip, False)
        if ttl == 2:
            return ProbeResult(IP_SUCCESS, 5.0, dest_ip, True)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)

    eng = _engine(probe_fn=probe_fn, resolve_fn=lambda ip: names.get(ip))
    eng.start("target.test", _fast_settings(resolve_dns=True))
    try:
        assert frozen.wait(10.0), "the flapping hop never reached 5 probes"
        hop = eng.hops()[0]
        # probes 0..4 alternated .1/.2/.1/.2/.1, so the visible address is .1 again
        assert hop.ip == "10.0.0.1", hop.ip
        assert hop.host == "odd.example.net", (hop.ip, hop.host)
    finally:
        gate.set()
        eng.stop()


def test_engine_reports_probe_unavailable_once_mid_run():
    import time

    from PySide6.QtCore import QCoreApplication

    from .probe import ProbeUnavailable
    app = QCoreApplication.instance() or QCoreApplication([])

    def dies(dest_ip, ttl, timeout_ms, size):
        raise ProbeUnavailable("handle gone")

    eng = _engine(probe_fn=dies)
    seen = []
    eng.error.connect(seen.append)
    eng.start("target.test", _fast_settings(max_hops=8))
    try:
        # emitted from a worker thread, so it arrives through the event loop
        def pumped():
            app.processEvents()
            return bool(seen)

        assert _wait_until(pumped), "a mid-run probe failure was silent"
        time.sleep(0.3)  # the other 7 workers die too, but must stay quiet
        app.processEvents()
        assert seen == ["handle gone"], seen
    finally:
        eng.stop()


def _settled(engine, tries=40):
    """The count after in-flight probes have landed: stable across two reads."""
    previous = -1
    for _ in range(tries):
        time.sleep(0.05)
        current = engine.total_sent()
        if current == previous:
            return current
        previous = current
    return previous


def test_engine_pause_stops_the_probes():
    import time

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.total_sent() >= 4), eng.total_sent()
        eng.pause()
        frozen = _settled(eng)   # let a probe already in flight land
        time.sleep(0.6)  # six intervals: a running engine would climb by dozens
        assert eng.total_sent() == frozen, (frozen, eng.total_sent())
    finally:
        eng.stop()


def test_engine_resume_continues_from_the_same_counters():
    import time

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.hops() and eng.hops()[0].sent >= 3), "no probes"
        eng.pause()
        time.sleep(0.3)
        rows = eng.hops()
        before = [(h.ttl, h.sent, h.recv) for h in rows]
        eng.resume()
        assert _wait_until(lambda: eng.hops()[0].sent > before[0][1]), "resume did not resume"
        after = eng.hops()
        assert [h.ttl for h in after] == [b[0] for b in before], (before, after)
        assert all(a is b for a, b in zip(after, rows)), "hop rows were rebuilt"
        for (ttl, sent, recv), hop in zip(before, after):
            assert hop.sent >= sent, (ttl, sent, hop.sent)   # continued, never reset
            assert hop.recv >= recv, (ttl, recv, hop.recv)
        assert eng.target == "target.test" and eng.target_ip == "9.9.9.9"
    finally:
        eng.stop()


def test_engine_is_running_while_paused():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    assert eng.is_paused() is False
    eng.pause()
    assert eng.is_running() is True, "pausing is not stopping"
    assert eng.is_paused() is True
    eng.stop()
    assert eng.is_running() is False
    assert eng.is_paused() is False
    eng.start("target.test", _fast_settings())  # a new run never starts paused
    try:
        assert eng.is_paused() is False
    finally:
        eng.stop()


def test_engine_stop_while_paused_is_prompt():
    import time

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.total_sent() > 0), "no probes"
        eng.pause()
        time.sleep(0.3)  # every worker is now parked in the pause wait
        t0 = time.monotonic()
        eng.stop()
        elapsed = time.monotonic() - t0
    finally:
        eng.stop()
    # 0.2, not 1.0: stop()'s own join ceiling is timeout_ms + 0.5 = 0.6 s here, so a
    # looser bound passes even when a parked worker never wakes on the stop event.
    assert elapsed < 0.2, elapsed
    assert eng.is_running() is False


def test_engine_pause_and_resume_are_idempotent():
    import time

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng.total_sent() > 0), "no probes"
        eng.pause()
        eng.pause()
        assert eng.is_paused() is True
        frozen = _settled(eng)      # a probe already in flight still lands
        time.sleep(0.4)
        assert eng.total_sent() == frozen, (frozen, eng.total_sent())
        eng.resume()
        eng.resume()
        assert eng.is_paused() is False
        assert _wait_until(lambda: eng.total_sent() > frozen), eng.total_sent()
    finally:
        eng.stop()


def test_engine_pause_on_a_stopped_engine_does_nothing():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine()
    eng.pause()   # must not raise
    eng.resume()  # must not raise
    assert eng.is_paused() is False
    assert eng.is_running() is False
    eng.start("target.test", _fast_settings())
    try:
        assert eng.is_paused() is False
        assert _wait_until(lambda: eng.total_sent() > 0), "a stopped-engine pause stuck"
    finally:
        eng.stop()


def test_engine_dest_worker_folds_probe_results_into_the_dest_row():
    """(a) The tcp/udp dest worker records sent/recv/rtt/note into self._dest."""
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest("tcp :443 open", ok=True, rtt=3.0))
    eng.start("target.test", _fast_settings(protocol="tcp", port=443))
    try:
        assert _wait_until(lambda: eng._dest.sent >= 2 and eng._dest.recv >= 2), \
            (eng._dest.sent, eng._dest.recv)
        assert eng._dest.ip == "9.9.9.9", eng._dest.ip
        assert eng._dest.note == "tcp :443 open", eng._dest.note
        assert eng._dest.last == 3.0, eng._dest.last
    finally:
        eng.stop()


def test_engine_dest_worker_counts_a_miss_as_loss_and_keeps_the_note():
    """A filtered probe (ok=False) is a miss: sent climbs, recv does not, and the note
    still rides on the dest row so the user sees why nothing came back."""
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest("tcp :80 filtered", ok=False))
    eng.start("target.test", _fast_settings(protocol="tcp", port=80))
    try:
        assert _wait_until(lambda: eng._dest.sent >= 3), eng._dest.sent
        assert eng._dest.recv == 0, eng._dest.recv
        assert eng._dest.loss_pct == 100.0, eng._dest.loss_pct
        assert eng._dest.note == "tcp :80 filtered", eng._dest.note
    finally:
        eng.stop()


def test_engine_tcp_snapshot_appends_a_dest_row_with_real_numbers():
    """(b) Snapshot in tcp mode appends a numbered dest row carrying the note and, once
    probed, Sent>0 - so it is not the pending placeholder."""
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest("tcp :443 open", ok=True, rtt=3.0))
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        assert _wait_until(lambda: eng.hops() and eng.hops()[-1].sent > 0), \
            [(h.ttl, h.sent) for h in eng.hops()]
        dest = eng.hops()[-1]
        # ICMP reaches the target at ttl 4 (default topology), so the dest row is numbered 4.
        assert dest.ttl == 4 and dest.note == "tcp :443 open", (dest.ttl, dest.note)
        assert dest.recv > 0, dest.recv
        assert dest.sent > 0, "must not read as the empty placeholder"
    finally:
        eng.stop()


def test_engine_tcp_dest_row_replaces_the_icmp_target_row():
    """(c) ICMP reaches the target at ttl 4 (see _fake_topology); in tcp mode the shown
    rows are the intermediates 1..3 plus the tcp dest row numbered at ttl 4 - it replaces
    the ICMP ttl-4 target row, because the destination is shown via tcp."""
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest("tcp :443 open", ok=True, rtt=3.0))
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        assert _wait_until(lambda: eng._final_ttl == 4 and eng._dest.sent > 0), \
            (eng._final_ttl, eng._dest.sent)
        ttls = [h.ttl for h in eng.hops()]
        assert ttls == [1, 2, 3, 4], ttls   # intermediates then the tcp dest row at ttl 4
        assert eng.hops()[-1].note == "tcp :443 open", eng.hops()[-1].note   # it's the dest, not ICMP
    finally:
        eng.stop()


def test_engine_tcp_keeps_midpath_unreachable_and_numbers_dest_past_it():
    """tcp/udp regression: a mid-path ICMP unreachable (a firewall, NOT the target)
    latches _final_ttl, but the tcp probe still reaches the real target. The firewall
    hop must stay visible and the dest row numbered one past it, not collapsed onto it."""
    from PySide6.QtCore import QCoreApplication
    from .probe import IP_DEST_HOST_UNREACHABLE, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl == 1:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 1.0, "10.0.0.1", False)
        # ttl 2+ hit an ICMP-filtering firewall (address != target 9.9.9.9).
        return ProbeResult(IP_DEST_HOST_UNREACHABLE, 2.0, "10.0.0.2", False, "host unreachable")

    eng = _engine(probe_fn=probe_fn, dest_probe_fn=_fake_dest("tcp :443 open", ok=True, rtt=9.0))
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        assert _wait_until(lambda: eng._final_ttl == 2 and eng._dest.sent > 0), \
            (eng._final_ttl, eng._dest.sent)
        hops = eng.hops()
        assert [h.ttl for h in hops] == [1, 2, 3], [h.ttl for h in hops]
        assert hops[1].note == "host unreachable" and hops[1].ip == "10.0.0.2", (hops[1].note, hops[1].ip)
        assert hops[2].note == "tcp :443 open", hops[2].note   # dest at ttl 3, firewall not dropped
    finally:
        eng.stop()


def test_engine_tcp_numbers_dest_when_target_ignores_icmp():
    """A tcp target that answers no ICMP at all: _final_ttl stays None, so the dest row
    is numbered max_answered+1 (one past the last ICMP responder)."""
    from PySide6.QtCore import QCoreApplication
    from .probe import IP_REQ_TIMED_OUT, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl <= 3:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, float(ttl), f"10.0.0.{ttl}", False)
        return ProbeResult(IP_REQ_TIMED_OUT, None, None, False)   # target + beyond ignore ICMP

    eng = _engine(probe_fn=probe_fn, dest_probe_fn=_fake_dest("tcp :443 open", ok=True, rtt=9.0))
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        assert _wait_until(lambda: eng._dest.sent > 0 and eng._final_ttl is None), \
            (eng._final_ttl, eng._dest.sent)
        hops = eng.hops()
        assert hops[-1].note == "tcp :443 open", hops[-1].note
        assert hops[-1].ttl == 4, hops[-1].ttl   # max_answered (3) + 1
    finally:
        eng.stop()


def test_engine_transient_unreachable_unlatches():
    """An unreachable latches the final hop; if that hop reverts to normal transit, the
    latch clears after FINAL_MISS_LIMIT so the parked tail resumes."""
    from PySide6.QtCore import QCoreApplication
    from .engine import FINAL_MISS_LIMIT
    from .probe import IP_DEST_HOST_UNREACHABLE, IP_TTL_EXPIRED_TRANSIT, ProbeResult
    QCoreApplication.instance() or QCoreApplication([])
    n = [0]

    def probe_fn(dest_ip, ttl, timeout_ms, size):
        if ttl != 2:
            return ProbeResult(IP_TTL_EXPIRED_TRANSIT, float(ttl), f"10.0.0.{ttl}", False)
        n[0] += 1  # only the ttl-2 worker touches this
        if n[0] == 1:
            return ProbeResult(IP_DEST_HOST_UNREACHABLE, 2.0, "10.0.0.2", False, "host unreachable")
        return ProbeResult(IP_TTL_EXPIRED_TRANSIT, 2.0, "10.0.0.2", False)  # then normal transit

    eng = _engine(probe_fn=probe_fn)
    eng.start("target.test", _fast_settings())
    try:
        assert _wait_until(lambda: eng._final_ttl is None and n[0] > FINAL_MISS_LIMIT), \
            (eng._final_ttl, n[0])
    finally:
        eng.stop()


def test_engine_spawns_no_dest_worker_in_icmp_mode():
    """(e) icmp mode runs no destination worker and shows no tcp/udp dest row."""
    import time
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    calls = []

    def spy(target, port, proto, timeout_ms):
        from .probe import DestResult
        calls.append(proto)
        return DestResult(True, 1.0, "x")

    eng = _engine(dest_probe_fn=spy)
    eng.start("target.test", _fast_settings())  # protocol defaults to icmp
    try:
        assert not any(t.name == "dest-probe" for t in eng._threads), \
            [t.name for t in eng._threads]
        time.sleep(0.4)
        assert calls == [], calls
    finally:
        eng.stop()


def test_engine_spawns_one_dest_worker_in_tcp_mode():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest())
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        dest_threads = [t for t in eng._threads if t.name == "dest-probe"]
        assert len(dest_threads) == 1, [t.name for t in eng._threads]
    finally:
        eng.stop()


def test_engine_dest_worker_honours_pause():
    import time
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    eng = _engine(dest_probe_fn=_fake_dest())
    eng.start("target.test", _fast_settings(protocol="tcp"))
    try:
        assert _wait_until(lambda: eng._dest.sent >= 2), eng._dest.sent
        eng.pause()
        time.sleep(0.3)                 # three intervals: let any in-flight probe land
        frozen = eng._dest.sent
        time.sleep(0.3)
        assert eng._dest.sent == frozen, (frozen, eng._dest.sent)
    finally:
        eng.stop()


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
