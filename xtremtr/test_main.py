"""Entry point tests. Run: QT_QPA_PLATFORM=offscreen python3 -m xtremtr.test_main [filter]"""

import sys

from .test_engine import run_tests
from .test_ui import _app


def test_entry_point_builds_a_window_without_starting_the_event_loop():
    import tempfile
    from pathlib import Path
    from .__main__ import build
    from .settings import Settings
    _app()
    window = build(Settings())
    window.settings_path = Path(tempfile.mkdtemp()) / "settings.ini"
    assert window.windowTitle() == "XtreMTR"
    assert window.table is not None
    pixmap = window.grab()
    assert pixmap.width() > 0 and pixmap.height() > 0
    window.close()


def test_launcher_finds_the_package_without_help_from_sys_path():
    # XtreMTR.pyw is what gets double-clicked on Windows, and some .pyw associations
    # start it without its own folder on sys.path - a real "No module named 'xtremtr'"
    # on the user's machine. runpy.run_path reproduces exactly that: __file__ is set,
    # the script's directory is not added. Foreign cwd and no PYTHONPATH on top, so
    # the launcher has nothing to lean on but itself.
    import os
    import subprocess
    import tempfile
    from pathlib import Path
    launcher = Path(__file__).parent.parent / "XtreMTR.pyw"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    env.pop("PYTHONPATH", None)
    code = f"import runpy; runpy.run_path({str(launcher)!r}, run_name='__main__')"
    with tempfile.TemporaryDirectory() as elsewhere:
        proc = subprocess.Popen([sys.executable, "-c", code], cwd=elsewhere, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            _, err = proc.communicate(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return          # still up after 6 s: it launched
    raise AssertionError(f"launcher exited with {proc.returncode}\n{err}")


def test_launcher_finds_the_package_whatever_case_the_folder_has():
    """Reported from Windows: extracted as XtreMTR\\ and `import xtremtr` raised
    ModuleNotFoundError. Windows filesystems are case-insensitive but Python is not -
    it verifies the found directory's case matches the name you asked for (PEP 235) -
    so a folder that Explorer happily opens is still not importable under the other
    spelling. Reproduces here directly, since Linux is case-sensitive outright."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    launcher = Path(__file__).parent.parent / "XtreMTR.pyw"
    with tempfile.TemporaryDirectory() as elsewhere:
        root = Path(elsewhere)
        shutil.copy(launcher, root / "XtreMTR.pyw")
        package = root / "XtreMTR"            # the spelling that broke it
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "__main__.py").write_text("def main(argv=None):\n    return 7\n")
        done = subprocess.run([sys.executable, str(root / "XtreMTR.pyw")],
                              cwd=tempfile.gettempdir(), capture_output=True, text=True)
    assert done.returncode == 7, (done.returncode, done.stderr[-500:])


if __name__ == "__main__":
    sys.exit(run_tests(dict(globals()), sys.argv))
