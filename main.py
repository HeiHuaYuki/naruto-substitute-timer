"""程序入口。"""

from __future__ import annotations

import os
import sys
import traceback

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFont, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402


def _excepthook(exc_type, exc, tb) -> None:
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    sys.stderr.write(text)
    try:
        QMessageBox.critical(None, "程序异常", text[-1500:])
    except Exception:
        pass


def main() -> int:
    sys.excepthook = _excepthook

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("火影替身计时")
    app.setApplicationDisplayName("火影忍者 · 替身计时器")
    app.setFont(QFont("Microsoft YaHei UI", 9))

    from app.theme import QSS

    app.setStyleSheet(QSS)

    from app.main_window import MainWindow

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
