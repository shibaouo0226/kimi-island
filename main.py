import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from kimi_island.island import KimiIsland


def main() -> int:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Moonshot.KimiIsland")
    app = QApplication(sys.argv)
    app.setApplicationName("Kimi Island")
    app.setQuitOnLastWindowClosed(False)
    icon_path = Path(__file__).resolve().parent / "assets" / "kimi_island.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    island = KimiIsland()
    island.show()
    QTimer.singleShot(0, island.reveal)
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        log_dir = Path.home() / "AppData" / "Local" / "KimiIsland"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
