"""Main desktop window for J.A.R.V.I.S-PC."""
from __future__ import annotations

import sys
from datetime import datetime

from PySide6.QtCore import QThread, Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QApplication, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

from jarvis_pc.commands import CommandRouter
from jarvis_pc.core_widget import CoreWidget
from jarvis_pc.speech import SpeechOutput, recognize_once
from jarvis_pc.system_monitor import SystemMonitor


class VoiceWorker(QThread):
    recognized = Signal(str)
    failed = Signal(str)

    def run(self) -> None:
        try:
            self.recognized.emit(recognize_once())
        except Exception as exc:
            self.failed.emit(str(exc))


class JarvisWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("J.A.R.V.I.S-PC")
        self.resize(980, 790)
        self.setMinimumSize(720, 650)
        self.router = CommandRouter()
        self.monitor = SystemMonitor()
        self.speech = SpeechOutput()
        self.voice_worker: VoiceWorker | None = None

        root = QWidget(self)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(34, 24, 34, 24)
        layout.setSpacing(12)

        title = QLabel("J.A.R.V.I.S")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 30px; font-weight: 600; color: #9bd6ff;")
        self.status = QLabel("SYSTEM STANDBY  •  OFFLINE COMMANDS READY")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("font-size: 11px; letter-spacing: 2px; color: #91a9c0;")
        self.core = CoreWidget()
        self.core.setFixedSize(220, 220)

        self.core_button = QPushButton("АКТИВИРОВАТЬ ЯДРО")
        self.core_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.core_button.clicked.connect(self.toggle_core)
        self.core_button.setStyleSheet(
            "QPushButton { background: #123b5e; color: #d8f1ff; border: 1px solid #347eae; "
            "border-radius: 12px; padding: 11px 22px; font-weight: 600; }"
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

        metrics_title = QLabel("МОНИТОРИНГ СИСТЕМЫ  •  ОБНОВЛЕНИЕ 1 С")
        metrics_title.setStyleSheet("font-size: 11px; letter-spacing: 1px; color: #91a9c0;")
        metrics_grid = QGridLayout()
        metrics_grid.setSpacing(8)
        self.metric_values: dict[str, QLabel] = {}
        for index, (name, initial) in enumerate([
            ("CPU", "— %"), ("RAM", "— %"), ("DOWNLOAD", "— Mbps"), ("UPLOAD", "— Mbps")
        ]):
            tile = QWidget()
            tile.setStyleSheet(
                "background: #101f2e; border: 1px solid #29445d; border-radius: 9px;"
            )
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(12, 8, 12, 8)
            caption = QLabel(name)
            caption.setStyleSheet("color: #91a9c0; font-size: 10px; letter-spacing: 1px;")
            value = QLabel(initial)
            value.setStyleSheet("color: #bce7ff; font-size: 19px; font-weight: 600;")
            tile_layout.addWidget(caption)
            tile_layout.addWidget(value)
            metrics_grid.addWidget(tile, index // 2, index % 2)
            self.metric_values[name] = value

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

        self.voice_button = QPushButton("ГОЛОСОВАЯ КОМАНДА · 5 СЕК")
        self.voice_button.clicked.connect(self.start_voice_input)
        self.voice_button.setStyleSheet(
            "QPushButton { background: #16344a; color: #bce7ff; border: 1px solid #347eae; "
            "border-radius: 9px; padding: 10px 16px; font-weight: 600; }"
            "QPushButton:hover { background: #204d6b; }"
            "QPushButton:disabled { color: #718394; background: #18232d; }"
        )

        terminal_title = QLabel("ЖУРНАЛ СОБЫТИЙ")
        terminal_title.setStyleSheet("font-size: 11px; letter-spacing: 2px; color: #91a9c0;")
        self.terminal = QTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setMaximumHeight(110)
        self.terminal.setStyleSheet(
            "QTextEdit { background: #07101a; color: #9bd6b1; border: 1px solid #20384d; "
            "border-radius: 8px; padding: 8px; font-family: Consolas; font-size: 12px; }"
        )

        layout.addWidget(title)
        layout.addWidget(self.status)
        layout.addLayout(core_row)
        layout.addLayout(button_row)
        layout.addWidget(metrics_title)
        layout.addLayout(metrics_grid)
        layout.addLayout(command_row)
        layout.addWidget(self.voice_button)
        layout.addWidget(terminal_title)
        layout.addWidget(self.terminal)
        self.setCentralWidget(root)
        self.setStyleSheet("QMainWindow, QWidget { background: #0b1420; }")
        self.log("Система запущена. Локальный режим готов.")
        self.log("Мониторинг CPU, RAM и сетевого трафика активен.")
        self.log("Микрофон открывается только по нажатию голосовой кнопки.")
        self.log("Введите «помощь», чтобы увидеть доступные команды.")

        self.metrics_timer = QTimer(self)
        self.metrics_timer.timeout.connect(self.update_metrics)
        self.metrics_timer.start(1000)
        self.update_metrics()

    def update_metrics(self) -> None:
        snapshot = self.monitor.sample()
        self.metric_values["CPU"].setText(f"{snapshot.cpu_percent:.0f} %")
        self.metric_values["RAM"].setText(
            f"{snapshot.ram_percent:.0f} %  ·  {snapshot.ram_used_mb:,} / "
            f"{snapshot.ram_total_mb:,} MB"
        )
        self.metric_values["DOWNLOAD"].setText(f"{snapshot.download_mbps:.2f} Mbps")
        self.metric_values["UPLOAD"].setText(f"{snapshot.upload_mbps:.2f} Mbps")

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

    def start_voice_input(self) -> None:
        if self.voice_worker is not None and self.voice_worker.isRunning():
            return
        self.voice_button.setEnabled(False)
        self.voice_button.setText("СЛУШАЮ · 5 СЕКУНД")
        self.log("Микрофон открыт по запросу. Произнесите локальную команду.")
        self.voice_worker = VoiceWorker(self)
        self.voice_worker.recognized.connect(self.on_voice_recognized)
        self.voice_worker.failed.connect(self.on_voice_failed)
        self.voice_worker.finished.connect(self.on_voice_finished)
        self.voice_worker.start()

    def on_voice_recognized(self, command: str) -> None:
        if not command:
            self.log("Речь не распознана.")
            return
        self.log(f"Распознано: {command}")
        self.command_input.setText(command)
        self.run_command()

    def on_voice_failed(self, error: str) -> None:
        self.log(f"Голосовой модуль: {error}")

    def on_voice_finished(self) -> None:
        self.voice_button.setEnabled(True)
        self.voice_button.setText("ГОЛОСОВАЯ КОМАНДА · 5 СЕК")

    def run_command(self) -> None:
        command = self.command_input.text().strip()
        if not command:
            return
        self.log(f"> {command}")
        response = self.router.handle(command)
        self.log(response)
        self.speech.speak(response)
        self.command_input.clear()

    def closeEvent(self, event) -> None:
        if self.voice_worker is not None and self.voice_worker.isRunning():
            self.voice_worker.wait(7000)
        super().closeEvent(event)

    def log(self, message: str) -> None:
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        self.terminal.append(f"[{timestamp}] {message}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("J.A.R.V.I.S-PC")
    window = JarvisWindow()
    window.show()
    sys.exit(app.exec())
