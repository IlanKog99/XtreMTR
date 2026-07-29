"""Entry point. Run with: python -m xtremtr"""

import sys

from PySide6.QtWidgets import QApplication

from . import APP_NAME
from .settings import Settings
from .window import MainWindow


def build(settings: Settings | None = None) -> MainWindow:
    """Construct the main window. Split out so tests can build it without exec()."""
    return MainWindow(settings or Settings.load())


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    window = build()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
