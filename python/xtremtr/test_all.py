"""Run the whole XtreMTR suite. Usage: QT_QPA_PLATFORM=offscreen python3 -m xtremtr.test_all [name-filter]"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from . import (
    test_engine,
    test_export,
    test_hoptable,
    test_main,
    test_prefs,
    test_probe,
    test_theme,
    test_window,
)
from .test_engine import run_tests
from .test_ui import _app

MODULES = (
    test_engine,
    test_export,
    test_hoptable,
    test_main,
    test_prefs,
    test_probe,
    test_theme,
    test_window,
)

if __name__ == "__main__":
    # Must exist before any test runs: test_engine's QCoreApplication tests would
    # otherwise claim the one-per-process app singleton first, and no later test
    # could then create the real QApplication the GUI tests need.
    _app()
    namespace = {}
    for module in MODULES:
        namespace.update(vars(module))
    sys.exit(run_tests(namespace, sys.argv))
