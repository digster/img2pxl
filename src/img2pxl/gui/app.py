"""QApplication bootstrap and ``main()`` entry point.

This module is what the ``img2pxl`` console script and ``python -m img2pxl``
both call. Keeping the bootstrap tiny — instantiate QApplication, instantiate
MainWindow, exec — means tests that need to spin up just one widget can
import the widget directly without dragging the whole application setup in.
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from img2pxl.gui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    """Launch the GUI. Returns the QApplication exit code."""
    argv = list(sys.argv if argv is None else argv)
    app = QApplication(argv)
    app.setApplicationName("img2pxl")
    app.setOrganizationName("digster")

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
