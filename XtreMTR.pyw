"""Double-click on Windows: .pyw runs pythonw.exe, no console. Same as python -m xtremtr."""

import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

try:
    # Import the package under whatever case it actually has on disk. Windows
    # filesystems are case-insensitive but Python is not: it checks that the
    # directory it found is spelled the way you asked for it, so an extraction that
    # produced XtreMTR\ rather than xtremtr\ fails `import xtremtr` with
    # ModuleNotFoundError even though Explorer opens the folder fine.
    package = next(d.name for d in HERE.iterdir()
                   if d.is_dir() and d.name.lower() == "xtremtr"
                   and (d / "__main__.py").is_file())
    sys.path.insert(0, str(HERE))
    sys.exit(importlib.import_module(package + ".__main__").main())
except StopIteration:
    raise SystemExit(f"XtreMTR: no xtremtr package folder next to {Path(__file__).name}")
except Exception:
    # pythonw.exe has no console and no stderr, so a startup failure - PySide6 not
    # installed, the wrong interpreter bound to .pyw - is an entirely silent
    # double-click. Leave the traceback somewhere the user can find and send.
    import traceback
    (HERE / "XtreMTR-error.log").write_text(traceback.format_exc())
    raise
