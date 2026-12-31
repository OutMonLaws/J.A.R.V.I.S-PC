"""Initial PySide6 desktop shell."""

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget


class JarvisWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("J.A.R.V.I.S-PC")
        self.resize(900, 600)
        self.setMinimumSize(640, 420)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(14)

        title = QLabel("J.A.R.V.I.S")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 34px; font-weight: 600; color: #78baff;")

        status = QLabel("SYSTEM STANDBY  •  LOCAL MODE READY")
        status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status.setStyleSheet("font-size: 12px; letter-spacing: 2px; color: #9aaec2;")

        note = QLabel("Desktop core initialized. Voice and command modules are next.")
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        note.setStyleSheet("font-size: 14px; color: #c5d0dc;")

        layout.addWidget(title)
        layout.addWidget(status)
        layout.addSpacing(18)
        layout.addWidget(note)
        self.setCentralWidget(central)
        self.setStyleSheet("QMainWindow, QWidget { background: #0b1420; }")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("J.A.R.V.I.S-PC")
    window = JarvisWindow()
    window.show()
    sys.exit(app.exec())
