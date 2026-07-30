"""Read and write settings.ini. Never raises on bad input - falls back to defaults."""

import configparser
from dataclasses import dataclass, replace
from pathlib import Path

LAYOUTS = ("full-bleed", "boxed-card", "sidebar")
FORMATS = ("csv", "html", "json", "text")
PROTOCOLS = ("icmp", "tcp", "udp")

# key -> (minimum, maximum), applied to whatever the file contains
CLAMPS = {
    "interval": (0.1, 2.0),
    "max_hops": (1, 64),
    "packet_size": (32, 1472),
    "timeout_ms": (100, 5000),
    "port": (1, 65535),
}


def settings_path() -> Path:
    """Beside the code: the whole app is one folder, nothing under %APPDATA%."""
    return Path(__file__).parent / "settings.ini"


def _clamp(name: str, value):
    lo, hi = CLAMPS[name]
    return max(lo, min(hi, value))


@dataclass
class Settings:
    interval: float = 1.0
    max_hops: int = 30
    packet_size: int = 64
    timeout_ms: int = 1000
    resolve_dns: bool = True
    protocol: str = "icmp"       # icmp = path only; tcp/udp adds a dest-port probe
    port: int = 443              # target port, only used when protocol is tcp/udp
    theme: str = "adwaita-dark"
    layout: str = "full-bleed"
    default_format: str = "csv"
    geometry: str = ""

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or settings_path()
        s = cls()
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(path, encoding="utf-8")
        except (configparser.Error, OSError):
            return s  # corrupt or unreadable: defaults, rewritten on next save

        def num(section, key, cast, current):
            raw = parser.get(section, key, fallback=None)
            if raw is None:
                return current
            try:
                return _clamp(key, cast(raw))
            except (TypeError, ValueError):
                return current

        s.interval = num("probe", "interval", float, s.interval)
        s.max_hops = num("probe", "max_hops", int, s.max_hops)
        s.packet_size = num("probe", "packet_size", int, s.packet_size)
        s.timeout_ms = num("probe", "timeout_ms", int, s.timeout_ms)
        # Port 0 means "unset" -> the default 443, then clamp (matches the Go port).
        raw_port = parser.get("probe", "port", fallback=None)
        if raw_port is not None:
            try:
                p = int(raw_port)
                s.port = _clamp("port", 443 if p == 0 else p)
            except (TypeError, ValueError):
                pass
        proto = parser.get("probe", "protocol", fallback=s.protocol).strip().lower()
        s.protocol = proto if proto in PROTOCOLS else "icmp"
        try:
            s.resolve_dns = parser.getboolean("probe", "resolve_dns", fallback=s.resolve_dns)
        except ValueError:
            pass

        s.theme = parser.get("appearance", "theme", fallback=s.theme).strip() or s.theme
        layout = parser.get("appearance", "layout", fallback=s.layout).strip()
        s.layout = layout if layout in LAYOUTS else "full-bleed"
        fmt = parser.get("export", "default_format", fallback=s.default_format).strip().lower()
        s.default_format = fmt if fmt in FORMATS else "csv"
        s.geometry = parser.get("window", "geometry", fallback="")
        return s

    def save(self, path: Path | None = None) -> None:
        path = path or settings_path()
        parser = configparser.ConfigParser(interpolation=None)
        parser["probe"] = {
            "interval": str(self.interval),
            "max_hops": str(self.max_hops),
            "packet_size": str(self.packet_size),
            "timeout_ms": str(self.timeout_ms),
            "resolve_dns": "true" if self.resolve_dns else "false",
            "protocol": self.protocol,
            "port": str(self.port),
        }
        parser["appearance"] = {"theme": self.theme, "layout": self.layout}
        parser["export"] = {"default_format": self.default_format}
        parser["window"] = {"geometry": self.geometry}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                parser.write(fh)
        except OSError:
            pass  # a read-only config dir must not take the app down

    def copy(self) -> "Settings":
        return replace(self)
