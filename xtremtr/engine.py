"""Trace engine: per-hop statistics, probe workers, and reverse-DNS resolution."""

import queue
import socket
import threading
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from . import probe as probe_module
from .probe import ProbeUnavailable
from .settings import Settings

# Consecutive misses at the destination hop before the row limit is released.
# High enough that ordinary packet loss at a lossy destination does not keep
# waking the parked workers above it, low enough that a real route change
# recovers within ten intervals.
FINAL_MISS_LIMIT = 10

# Loss trend: the arrow follows the Loss% figure the user is watching. Every
# TREND_EVERY probes the figure is compared with what it was at the previous
# sample; a move of less than one probe's worth is treated as steady, so the
# arrow does not chase rounding.
TREND_EVERY = 5
TREND_MIN = 0.2      # percentage points


@dataclass
class HopStats:
    """Running totals for one hop. Every update is O(1) - samples are never stored."""

    ttl: int
    ip: str | None = None
    host: str | None = None
    sent: int = 0
    recv: int = 0
    last: float | None = None
    best: float | None = None
    worst: float | None = None
    _total: float = field(default=0.0, repr=False)
    _trend: int = field(default=0, repr=False)
    _ref_loss: float = field(default=0.0, repr=False)
    _ref_at: int = field(default=0, repr=False)

    def record(self, rtt_ms: float | None, from_ip: str | None = None) -> None:
        self.sent += 1
        if from_ip and from_ip != self.ip:
            self.ip = from_ip
            self.host = None  # the hostname belonged to the previous address
        if rtt_ms is not None:
            self.recv += 1
            self._total += rtt_ms
            self.last = rtt_ms
            self.best = rtt_ms if self.best is None else min(self.best, rtt_ms)
            self.worst = rtt_ms if self.worst is None else max(self.worst, rtt_ms)
        # Last, so loss_pct already counts this probe - sampling any earlier reads
        # every reply as a loss, and a perfectly clean hop grows arrows.
        if self.sent - self._ref_at >= TREND_EVERY:
            self._sample_trend()

    @property
    def loss_pct(self) -> float:
        if self.sent == 0:
            return 0.0
        return 100.0 * (self.sent - self.recv) / self.sent

    def _sample_trend(self) -> None:
        """Which way the displayed figure has moved since the last sample."""
        now = self.loss_pct
        delta = now - self._ref_loss
        # One probe can shift a cumulative percentage by 100/sent on its own, so
        # require more than that before calling it a direction.
        floor = max(TREND_MIN, 100.0 / self.sent)
        self._trend = 0 if abs(delta) < floor else (1 if delta > 0 else -1)
        self._ref_loss = now
        self._ref_at = self.sent

    @property
    def loss_trend(self) -> int:
        """+1 while the Loss% figure is climbing, -1 while it falls, 0 when steady."""
        return self._trend

    @property
    def avg(self) -> float | None:
        if self.recv == 0:
            return None
        return self._total / self.recv

    @property
    def label(self) -> str:
        return self.host or self.ip or "???"


def default_resolve(ip: str) -> str | None:
    """Reverse-DNS one address. Returns None rather than raising."""
    try:
        return socket.gethostbyaddr(ip)[0]
    except (OSError, socket.herror, socket.gaierror):
        return None


class TraceEngine(QObject):
    """Runs one probe thread per hop plus one resolver thread.

    The probe, resolver, hostname-lookup and preflight functions are injectable so the
    engine can be exercised without touching the network.
    """

    status_changed = Signal(str)  # "running" | "idle"
    error = Signal(str)

    def __init__(self, probe_fn=None, resolve_fn=None, lookup_fn=None,
                 preflight_fn=None, parent=None):
        super().__init__(parent)
        self._probe = probe_fn or probe_module.send_echo
        self._resolve = resolve_fn or default_resolve
        self._lookup = lookup_fn or socket.gethostbyname
        self._preflight = preflight_fn or probe_module.preflight

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._threads: list[threading.Thread] = []
        self._hops: dict[int, HopStats] = {}
        self._dns_cache: dict[str, str] = {}  # ip -> name; "" means a lookup is in flight
        self._resolve_q: queue.Queue = queue.Queue()
        self._final_ttl: int | None = None
        self._final_misses = 0
        self._probe_error_sent = False
        self._running = False
        self._settings = Settings()

        self.target = ""
        self.target_ip = ""
        self.started_at: float | None = None

    # -- lifecycle ---------------------------------------------------------

    def start(self, target: str, settings: Settings) -> bool:
        """Begin tracing. Returns False and emits `error` if it could not start."""
        if self._running:
            return False
        target = target.strip()
        if not target:
            self.error.emit("Enter a hostname or IP address.")
            return False

        try:
            self._preflight()
        except ProbeUnavailable as exc:
            self.error.emit(str(exc))
            return False

        try:
            target_ip = self._lookup(target)
        except (socket.gaierror, OSError):
            self.error.emit(f"Cannot resolve host: {target}")
            return False

        self._paused.clear()  # a pause never survives into the next run
        with self._lock:
            self._stop = threading.Event()
            self._hops = {ttl: HopStats(ttl=ttl) for ttl in range(1, settings.max_hops + 1)}
            self._dns_cache = {}
            self._resolve_q = queue.Queue()
            self._final_ttl = None
            self._final_misses = 0
            self._probe_error_sent = False
            self._settings = settings.copy()
            self.target = target
            self.target_ip = target_ip

        self.started_at = time.monotonic()
        self._running = True
        self._threads = [
            threading.Thread(target=self._worker, args=(ttl,), daemon=True,
                             name=f"probe-ttl-{ttl}")
            for ttl in range(1, settings.max_hops + 1)
        ]
        if settings.resolve_dns:
            self._threads.append(
                threading.Thread(target=self._resolver, daemon=True, name="resolver")
            )
        for t in self._threads:
            t.start()
        self.status_changed.emit("running")
        return True

    def stop(self) -> None:
        if not self._running:
            return
        self._stop.set()
        # ponytail: joining on the GUI thread can block for up to one probe timeout.
        # One shared deadline, not one grace period per thread, so a wedged run costs
        # the GUI a single timeout instead of max_hops of them.
        # Move to a QThread-hosted shutdown if even that becomes noticeable.
        deadline = time.monotonic() + self._settings.timeout_ms / 1000.0 + 0.5
        for t in self._threads:
            t.join(timeout=max(0.0, deadline - time.monotonic()))
        self._threads = []
        self._running = False
        self.status_changed.emit("idle")

    def pause(self) -> None:
        """Park the workers. Every statistic keeps its value; the run stays running."""
        if self._running:
            self._paused.set()

    def resume(self) -> None:
        if self._running:
            self._paused.clear()

    def is_running(self) -> bool:
        return self._running

    def is_paused(self) -> bool:
        return self._running and self._paused.is_set()

    # -- data --------------------------------------------------------------

    def hops(self) -> list[HopStats]:
        """Rows worth showing: everything up to the destination, or up to the last
        hop that has ever answered while the destination is still unknown."""
        with self._lock:
            if not self._hops:
                return []
            if self._final_ttl is not None:
                limit = self._final_ttl
            else:
                answered = [t for t, h in self._hops.items() if h.recv > 0]
                limit = max(answered) if answered else 1
            return [self._hops[t] for t in sorted(self._hops) if t <= limit]

    def total_sent(self) -> int:
        with self._lock:
            return sum(h.sent for h in self._hops.values())

    # -- workers -----------------------------------------------------------

    def _worker(self, ttl: int) -> None:
        settings = self._settings
        stop = self._stop
        try:
            while not stop.is_set():
                if self._paused.is_set():
                    # Same park as below: waiting on the stop event means stop()
                    # wakes this thread at once instead of after the interval.
                    stop.wait(settings.interval)
                    continue
                started = time.monotonic()
                with self._lock:
                    final = self._final_ttl
                if final is not None and ttl > final:
                    # Past the destination: park rather than exit, so this hop comes
                    # back if the route lengthens and the latch clears.
                    stop.wait(settings.interval)
                    continue

                try:
                    result = self._probe(self.target_ip, ttl, settings.timeout_ms,
                                         settings.packet_size)
                except ProbeUnavailable as exc:
                    with self._lock:
                        first = not self._probe_error_sent
                        self._probe_error_sent = True
                    if first:
                        self.error.emit(str(exc))
                    return
                except Exception:
                    result = None  # a transient failure counts as a lost packet

                # A probe can outlive the run that started it. Anything published from
                # here on would land in the *next* run's state, so drop it.
                if stop.is_set():
                    return

                new_ip = None
                with self._lock:
                    hop = self._hops.get(ttl)
                    if hop is None:
                        return
                    if result is None:
                        hop.record(None, None)
                    else:
                        hop.record(result.rtt_ms, result.from_ip)
                        if result.reached and (self._final_ttl is None or ttl < self._final_ttl):
                            self._final_ttl = ttl
                        if result.from_ip:
                            cached = self._dns_cache.get(result.from_ip)
                            if cached:
                                hop.host = cached  # record() dropped it with the old address
                            elif result.from_ip not in self._dns_cache:
                                self._dns_cache[result.from_ip] = ""  # in flight
                                new_ip = result.from_ip
                    if ttl == self._final_ttl:
                        if result is not None and result.reached:
                            self._final_misses = 0
                        else:
                            self._final_misses += 1
                            if self._final_misses >= FINAL_MISS_LIMIT:
                                # The destination stopped answering here: unlatch and let
                                # the parked workers find the new tail. FINAL_MISS_LIMIT
                                # misses so a single rate-limited reply cannot flap the table.
                                self._final_ttl = None
                                self._final_misses = 0

                if new_ip and settings.resolve_dns:
                    self._resolve_q.put(new_ip)

                elapsed = time.monotonic() - started
                stop.wait(max(0.0, settings.interval - elapsed))
        finally:
            probe_module.close_thread_handle()

    def _resolver(self) -> None:
        stop = self._stop
        while not stop.is_set():
            try:
                ip = self._resolve_q.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                name = self._resolve(ip)
            except Exception:
                name = None
            if stop.is_set():
                return  # this lookup belongs to a run that is over
            if not name:
                continue
            with self._lock:
                self._dns_cache[ip] = name
                for hop in self._hops.values():
                    if hop.ip == ip:
                        hop.host = name
