"""Main desktop window for J.A.R.V.I.S-PC."""

from __future__ import annotations

import sys
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from jarvis_pc.commands import CommandRouter
from jarvis_pc.core_widget import CoreWidget


class JarvisWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("J.A.R.V.I.S-PC")
        self.resize(980, 720)
        self.setMinimumSize(720, 560)
        self.router = CommandRouter()

        root = QWidget(self)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(34, 28, 34, 28)
        layout.setSpacing(14)

        title = QLabel("J.A.R.V.I.S")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 30px; font-weight: 600; color: #9bd6ff;")

        self.status = QLabel("SYSTEM STANDBY  •  OFFLINE COMMANDS READY")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("font-size: 11px; letter-spacing: 2px; color: #91a9c0;")

        self.core = CoreWidget()
        self.core.setFixedSize(250, 250)

        self.core_button = QPushButton("АКТИВИРОВАТЬ ЯДРО")
        self.core_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.core_button.clicked.connect(self.toggle_core)
        self.core_button.setStyleSheet(
            "QPushButton { background: #123b5e; color: #d8f1ff; border: 1px solid #347eae; "
            "border-radius: 12px; padding: 12px 22px; font-weight: 600; }"
            "QPushButton:hover { background: #1b527c; }"
        )

        core_row = QHBoxLayout()
        core_row.addStretch()
        core_row.addWidget(self.core)
        core_row.addStretch()

        button_row = QHBoxLayout()
        button_row.addStretch()
        button_row.addWidget(self.core_button)
        button_row.addStretch()

        self.command_input = QLineEdit()
        self.command_input.setPlaceholderText("Введите локальную команду… например: открой блокнот")
        self.command_input.returnPressed.connect(self.run_command)
        self.command_input.setStyleSheet(
            "QLineEdit { background: #101f2e; color: #e4f2ff; border: 1px solid #29445d; "
            "border-radius: 9px; padding: 12px; }"
        )

        self.send_button = QPushButton("ВЫПОЛНИТЬ")
        self.send_button.clicked.connect(self.run_command)
        self.send_button.setStyleSheet(
            "QPushButton { background: #1c6a9c; color: white; border: 0; border-radius: 9px; "
            "padding: 10px 16px; font-weight: 600; }"
            "QPushButton:hover { background: #2784bd; }"
        )

        command_row = QHBoxLayout()
        command_row.addWidget(self.command_input, 1)
        command_row.addWidget(self.send_button)

        terminal_title = QLabel("ЖУРНАЛ СОБЫТИЙ")
        terminal_title.setStyleSheet("font-size: 11px; letter-spacing: 2px; color: #91a9c0;")
        self.terminal = QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setMaximumHeight(125)
        self.terminal.setStyleSheet(
            "QTextEdit { background: #07101a; color: #9bd6b1; border: 1px solid #20384d; "
            "border-radius: 8px; padding: 8px; font-family: Consolas; font-size: 12px; }"
        )

        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addLayout(core_row)
        layout.addLayout(button_row)
        layout.addSpacing(8)
        layout.addLayout(command_row)
        layout.addWidget(terminal_title)
        layout.addWidget(self.terminal)
        self.setCentralWidget(root)
        self.setStyleSheet("QMainWindow, QWidget { background: #0b1420; }")
        self.log("Система запущена. Локальный режим готов.")
        self.log("Введите «помощь», чтобы увидеть доступные команды.")

    def toggle_core(self) -> None:
        active = not self.core.active
        self.core.set_active(active)
        if active:
            self.status.setText("CORE ACTIVE  •  LOCAL MODE")
            self.core_button.setText("ДЕАКТИВИРОВАТЬ ЯДРО")
            self.log("Ядро активировано вручную.")
        else:
            self.status.setText("SYSTEM STANDBY  •  OFFLINE COMMANDS READY")
            self.core_button.setText("АКТИВИРОВАТЬ ЯДРО")
            self.log("Ядро переведено в режим ожидания.")

    def run_command(self) -> None:
        command = self.command_input.text().strip()
        if not command:
            return
        self.log(f"> {command}")
        response = self.router.handle(command)
        self.log(response)
        self.command_input.clear()

    def log(self, message: str) -> None:
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        self.terminal.append(f"[{timestamp}] {message}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("J.A.R.V.I.S-PC")
    window = JarvisWindow()
    window.show()
    sys.exit(app.exec())
