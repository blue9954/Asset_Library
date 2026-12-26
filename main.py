"""
main.py — SD Library Tool GUI 진입점
"""
import signal
import sys
import multiprocessing

from PySide6.QtWidgets import QApplication

from core.version import APP_VERSION
from ui.main_window import MainWindow


def main() -> None:
    # Windows 멀티프로세싱 필수 guard
    multiprocessing.freeze_support()

    app = QApplication(sys.argv)
    app.setApplicationName("Asset Library Tool")
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("DCC Toolset")

    # Ctrl+C가 Qt 이벤트 루프를 통해 전파되지 않고 앱을 깔끔하게 종료하도록 처리
    signal.signal(signal.SIGINT, lambda *_: app.quit())

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
