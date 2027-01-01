"""Main desktop window for J.A.R.V.I.S."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from pathlib import Path
from datetime import datetime

from PySide6.QtCore import QDateTime, QThread, Qt, Signal, QTimer, QSettings
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QInputDialog,
    QMessageBox, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget,
)

from jarvis_pc.commands import CommandRouter
from jarvis_pc import browser_control
from jarvis_pc.plugins import PluginError, PluginManager
from jarvis_pc.core_widget import CoreWidget
from jarvis_pc import integrations
from jarvis_pc.speech import SpeechOutput, listen_continuously
from jarvis_pc.system_monitor import SystemMonitor
from jarvis_pc.install_counter import record_first_launch


class WakeWordWorker(QThread):
    event_received = Signal(str, str)
    failed = Signal(str)

    def __init__(self, speaking_event: threading.Event | None = None, device_name: str = "", parent=None) -> None:
        super().__init__(parent)
        self.stop_event = threading.Event()
        self.speaking_event = speaking_event
        self.device_name = device_name

    def run(self) -> None:
        try:
            for event, value in listen_continuously(self.stop_event, self.speaking_event, self.device_name):
                if self.stop_event.is_set():
                    break
                self.event_received.emit(event, value)
        except Exception as exc:
            if not self.stop_event.is_set():
                self.failed.emit(str(exc))

    def stop(self) -> None:
        self.stop_event.set()


class PingWorker(QThread):
    latency_updated = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.stop_event = threading.Event()

    def run(self) -> None:
        while not self.stop_event.is_set():
            latency = self.measure_ping()
            self.latency_updated.emit(latency)
            self.stop_event.wait(5)

    @staticmethod
    def measure_ping() -> float:
        try:
            ping_exe = str(
                Path(
                    os.environ.get("SystemRoot", r"C:\Windows")
                ) / "System32" / "PING.EXE"
            )
            if not Path(ping_exe).is_file():
                return -1.0
            result = subprocess.run(
                [ping_exe, "-n", "1", "-w", "1500", "1.1.1.1"],
                capture_output=True,
                text=True,
                encoding="cp866",
                errors="replace",
                timeout=2,
                shell=False,
                close_fds=True,
                check=False,
            )
            match = re.search(r"time[=<]\s*(\d+)\s*ms", result.stdout, re.IGNORECASE)
            if result.returncode == 0 and match:
                return float(match.group(1))
            if result.returncode == 0 and re.search(r"time<1ms", result.stdout, re.IGNORECASE):
                return 1.0
        except (OSError, subprocess.SubprocessError):
            pass
        return -1.0

    def stop(self) -> None:
        self.stop_event.set()


class IntegrationWorker(QThread):
    """Run account API requests outside the GUI thread."""

    completed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, action: str, payload: dict[str, str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.action = action
        self.payload = payload or {}

    def run(self) -> None:
        try:
            if self.action == "mail":
                items = integrations.list_recent_emails()
                details = "\n\n".join(
                    f"{item['subject']}\nОт: {item['from']}\n{item['date']}"
                    for item in items
                )
                title = "Gmail"
                message = details or "Входящих писем нет."
            elif self.action == "calendar":
                items = integrations.list_upcoming_events()
                details = "\n".join(
                    f"{item['start']} — {item['summary']}" for item in items
                )
                title = "Google Calendar"
                message = details or "Предстоящих событий нет."
            elif self.action == "send_mail":
                message_id = integrations.send_email(
                    self.payload["recipient"], self.payload["subject"], self.payload["body"]
                )
                title = "Gmail"
                message = f"Письмо отправлено. Идентификатор: {message_id or 'получен'}"
            elif self.action == "create_event":
                event_id = integrations.create_calendar_event(
                    self.payload["summary"], self.payload["start"],
                    self.payload["end"], self.payload.get("description", ""),
                )
                title = "Google Calendar"
                message = f"Событие создано. Идентификатор: {event_id or 'получен'}"
            else:
                items = integrations.list_github_repositories()
                details = "\n".join(
                    f"{item['name']} — {item['description']}" for item in items
                )
                title = "GitHub"
                message = details or "Репозитории не найдены."
            self.completed.emit(title, message)
        except integrations.IntegrationError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"Неожиданная ошибка подключения: {exc}")


def integration_action_for(command: str) -> str | None:
    """Map explicit Russian phrases to read-only connected-account actions."""
    normalized = " ".join(command.lower().replace("ё", "е").split())
    phrases = {
        "mail": (
            "проверь почту", "проверь мою почту", "прочитай почту",
            "последние письма", "что в почте", "есть ли новые письма",
        ),
        "calendar": (
            "какие у меня сегодня события", "что у меня сегодня",
            "расписание", "события календаря", "ближайшие события",
            "что в календаре",
        ),
        "github": (
            "мои репозитории", "покажи репозитории", "репозитории github",
            "мои проекты на github",
        ),
        "compose_mail": ("отправить письмо", "напиши письмо", "новое письмо"),
        "compose_event": ("создать событие", "добавить событие", "запланировать событие"),
    }
    for action, variants in phrases.items():
        if normalized in variants:
            return action
    return None


def parse_voice_datetime(value: str) -> datetime | None:
    """Parse common spoken date/time renderings without guessing missing values."""
    cleaned = " ".join(value.lower().replace(" в ", " ").split())
    for pattern in ("%d.%m.%Y %H:%M", "%d %m %Y %H %M",
                    "%d.%m.%Y %H %M", "%d %m %Y %H:%M"):
        try:
            return datetime.strptime(cleaned, pattern)
        except ValueError:
            continue
    return None


def is_voice_draft_cancel_command(command: str) -> bool:
    """Recognize explicit cancellation phrases while a draft dialog is open."""
    normalized = " ".join(command.lower().replace("ё", "е").split())
    return normalized in {
        "отмена", "отмени", "отмени письмо", "отмени событие",
        "отменить письмо", "отменить событие", "закрыть черновик",
        "отмени черновик", "отменить черновик",
    }


def parse_voice_draft_command(command: str, kind: str) -> tuple[str, str] | None:
    """Parse and bound voice data before it can enter an email/event draft."""
    if not isinstance(command, str) or len(command) > 100_512:
        return None
    normalized = " ".join(command.lower().replace("ё", "е").split())
    prefixes = {
        "email": {
            "recipient": ("получатель ", "кому "),
            "subject": ("тема письма ", "тема "),
            "body": ("текст ", "текст письма ", "сообщение "),
        },
        "event": {
            "summary": ("название ", "событие "),
            "start": ("начало ", "начать "),
            "end": ("окончание ", "конец "),
            "description": ("описание ", "подробности "),
        },
    }
    limits = {
        "recipient": 254, "subject": 200, "body": 100_000,
        "summary": 200, "start": 32, "end": 32, "description": 5_000,
    }
    for field, variants in prefixes.get(kind, {}).items():
        for prefix in variants:
            if normalized.startswith(prefix):
                value = command.strip()[len(prefix):].strip()
                if not value or len(value) > limits[field]:
                    return None
                if any(ord(char) < 32 or ord(char) == 127 for char in value):
                    return None
                if field == "recipient":
                    from email.headerregistry import Address
                    if any(char in value for char in "\r\n,;<>"):
                        return None
                    try:
                        parsed = Address(addr_spec=value)
                    except (TypeError, ValueError):
                        return None
                    if parsed.addr_spec != value or "@" not in value:
                        return None
                if field in {"subject", "summary"} and any(
                    char in value for char in "\r\n"
                ):
                    return None
                return field, value
    return None


class EmailComposerDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новое письмо Gmail")
        self.setMinimumWidth(460)
        layout = QFormLayout(self)
        self.recipient = QLineEdit()
        self.recipient.setPlaceholderText("name@example.com")
        self.subject = QLineEdit()
        self.body = QTextEdit()
        self.body.setMinimumHeight(150)
        layout.addRow("Получатель:", self.recipient)
        layout.addRow("Тема:", self.subject)
        layout.addRow("Сообщение:", self.body)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Продолжить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def payload(self) -> dict[str, str]:
        return {
            "recipient": self.recipient.text().strip(),
            "subject": self.subject.text().strip(),
            "body": self.body.toPlainText().strip(),
        }


class CalendarEventDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Новое событие Google Calendar")
        self.setMinimumWidth(460)
        layout = QFormLayout(self)
        self.summary = QLineEdit()
        self.description = QTextEdit()
        self.description.setMaximumHeight(90)
        self.start = QDateTimeEdit(QDateTime.currentDateTime().addSecs(3600))
        self.end = QDateTimeEdit(QDateTime.currentDateTime().addSecs(7200))
        for field in (self.start, self.end):
            field.setCalendarPopup(True)
            field.setDisplayFormat("dd.MM.yyyy HH:mm")
        layout.addRow("Название:", self.summary)
        layout.addRow("Начало:", self.start)
        layout.addRow("Окончание:", self.end)
        layout.addRow("Описание:", self.description)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Продолжить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def payload(self) -> dict[str, str]:
        return {
            "summary": self.summary.text().strip(),
            "start": self.start.dateTime().toPython().astimezone().isoformat(),
            "end": self.end.dateTime().toPython().astimezone().isoformat(),
            "description": self.description.toPlainText().strip(),
        }


class IntegrationsDialog(QMessageBox):
    """Compact account connection interface."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Подключения J.A.R.V.I.S")
        self.setIcon(QMessageBox.Icon.Information)
        self.setText("Внешние аккаунты")
        self.setInformativeText(
            "GitHub подключается через Personal Access Token. Gmail и Google Calendar "
            "используют единый безопасный вход Google OAuth."
        )
        self.setStandardButtons(QMessageBox.StandardButton.Close)
        self.setDetailedText(
            "GitHub: создайте Fine-grained Personal Access Token на github.com/settings/personal-access-tokens. "
            "Выдавайте только нужные права.\n\n"
            "Google: в Google Cloud Console включите Gmail API и Google Calendar API, "
            "настройте OAuth consent screen и создайте OAuth Client ID типа Desktop app. "
            "Скачайте JSON-файл клиента. J.A.R.V.I.S откроет окно входа Google.\n\n"
            "Токены хранятся в хранилище учётных данных Windows, а не в репозитории."
        )
        self.github_button = self.addButton("Подключить GitHub", QMessageBox.ButtonRole.ActionRole)
        self.google_button = self.addButton("Подключить Gmail + Calendar", QMessageBox.ButtonRole.ActionRole)
        self.disconnect_github_button = self.addButton("Отключить GitHub", QMessageBox.ButtonRole.DestructiveRole)
        self.disconnect_google_button = self.addButton("Отключить Google", QMessageBox.ButtonRole.DestructiveRole)
        self.github_repos_button = self.addButton("Мои репозитории", QMessageBox.ButtonRole.ActionRole)
        self.gmail_button = self.addButton("Последние письма", QMessageBox.ButtonRole.ActionRole)
        self.calendar_button = self.addButton("Ближайшие события", QMessageBox.ButtonRole.ActionRole)
        self.github_button.clicked.connect(self.connect_github)
        self.google_button.clicked.connect(self.connect_google)
        self.disconnect_github_button.clicked.connect(lambda: self.disconnect_provider("github"))
        self.disconnect_google_button.clicked.connect(lambda: self.disconnect_provider("google"))
        self.github_repos_button.clicked.connect(self.show_repositories)
        self.gmail_button.clicked.connect(self.show_emails)
        self.calendar_button.clicked.connect(self.show_events)
        self.refresh_status()

    def refresh_status(self) -> None:
        try:
            github = "подключён" if integrations.is_connected("github") else "не подключён"
            google = "подключён" if integrations.is_connected("google") else "не подключён"
            self.setText(f"GitHub: {github}\nGmail + Calendar: {google}")
        except integrations.IntegrationError:
            self.setText('Модули подключений не установлены. Выполните pip install -e ".[integrations]".')

    def connect_github(self) -> None:
        token, accepted = QInputDialog.getText(
            self, "GitHub", "Вставьте Personal Access Token:",
            QLineEdit.EchoMode.Password,
        )
        if not accepted or not token.strip():
            return
        try:
            login = integrations.connect_github(token)
            QMessageBox.information(self, "GitHub", f"Аккаунт @{login} успешно подключён.")
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "Ошибка GitHub", str(exc))
        self.refresh_status()

    def connect_google(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите OAuth client JSON", "", "JSON files (*.json)"
        )
        if not path:
            return
        try:
            account = integrations.connect_google(path)
            QMessageBox.information(self, "Google", f"Аккаунт {account} успешно подключён.")
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "Ошибка Google", str(exc))
        self.refresh_status()

    def show_repositories(self) -> None:
        try:
            items = integrations.list_github_repositories()
            details = "\n".join(f"{item['name']} — {item['description']}" for item in items)
            QMessageBox.information(self, "GitHub", details or "Репозитории не найдены.")
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "GitHub", str(exc))

    def show_emails(self) -> None:
        try:
            items = integrations.list_recent_emails()
            details = "\n\n".join(
                f"{item['subject']}\nОт: {item['from']}\n{item['date']}" for item in items
            )
            QMessageBox.information(self, "Gmail — последние письма", details or "Входящих писем нет.")
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "Gmail", str(exc))

    def show_events(self) -> None:
        try:
            items = integrations.list_upcoming_events()
            details = "\n".join(f"{item['start']} — {item['summary']}" for item in items)
            QMessageBox.information(
                self, "Google Calendar — ближайшие события",
                details or "Предстоящих событий нет.",
            )
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "Google Calendar", str(exc))

    def disconnect_provider(self, provider: str) -> None:
        integrations.disconnect(provider)
        self.refresh_status()


class PluginsDialog(QDialog):
    """Install and remove local .jarvisplugin packages."""

    def __init__(self, manager: PluginManager, parent=None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setWindowTitle("Плагины J.A.R.V.I.S")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.plugin_list = QTextEdit()
        self.plugin_list.setReadOnly(True)
        self.plugin_list.setMinimumHeight(180)
        layout.addWidget(QLabel("Установленные модули"))
        layout.addWidget(self.plugin_list)
        row = QHBoxLayout()
        install = QPushButton("УСТАНОВИТЬ ФАЙЛ")
        remove = QPushButton("УДАЛИТЬ ВЫБРАННЫЙ ID")
        close = QPushButton("ЗАКРЫТЬ")
        install.clicked.connect(self.choose_package)
        remove.clicked.connect(self.remove_plugin)
        close.clicked.connect(self.accept)
        row.addWidget(install)
        row.addWidget(remove)
        row.addWidget(close)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        plugins = self.manager.list_plugins()
        if not plugins:
            self.plugin_list.setPlainText("Плагины пока не установлены.")
            return
        self.plugin_list.setPlainText("\n\n".join(
            f"{item['name']}  v{item['version']}\nID: {item['id']}\n"
            f"{item['description']}\nКоманды: {', '.join(item['commands'])}\n"
            f"Разрешения: {', '.join(item['permissions']) or 'не заявлены'}"
            for item in plugins
        ))

    def choose_package(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите плагин J.A.R.V.I.S", "", "J.A.R.V.I.S plugin (*.jarvisplugin)"
        )
        if path:
            self.install_package(path)

    def install_package(self, path: str) -> None:
        answer = QMessageBox.warning(
            self, "Проверка безопасности плагина",
            "Плагин содержит исполняемый код Python. Он запускается только в отдельном "
            "Windows AppContainer: без сетевых capabilities, с запретом дочерних процессов, "
            "проверкой SID и лимитами ресурсов. Доступ к файлам выдаётся точечно. Если "
            "AppContainer или интерактивный рабочий стол недоступен, запуск блокируется. "
            "Перед первым запуском J.A.R.V.I.S автоматически проверит запрет доступа к "
            "пользовательским файлам, Credential Manager, сети и дочерним процессам. "
            "Если хотя бы одна проверка не пройдёт, сторонние плагины останутся заблокированы. "
            "Устанавливайте только код, которому доверяете. Продолжить?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            manifest = self.manager.install(path)
            QMessageBox.information(
                self, "Плагин установлен",
                f"{manifest['name']} v{manifest['version']} установлен. Запуск разрешён только через Windows AppContainer.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка установки", str(exc))
        self.refresh()

    def remove_plugin(self) -> None:
        plugin_id, accepted = QInputDialog.getText(
            self, "Удаление плагина", "Введите точный ID плагина:"
        )
        if not accepted or not plugin_id.strip():
            return
        try:
            self.manager.remove(plugin_id.strip())
            QMessageBox.information(self, "Плагины", "Плагин удалён.")
        except PluginError as exc:
            QMessageBox.warning(self, "Плагины", str(exc))
        self.refresh()


class BrowserSettingsDialog(QDialog):
    """Choose the browser J.A.R.V.I.S uses for generic browser requests."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки браузера")
        self.setMinimumWidth(390)
        settings = QSettings("OutMonLaws", "JARVIS-PC")
        layout = QFormLayout(self)
        self.browser_choice = QComboBox()
        self.browser_choice.addItem("Системный браузер по умолчанию", "")
        installed = browser_control.installed_browsers()
        for key, label in browser_control.BROWSER_NAMES.items():
            if key in installed:
                self.browser_choice.addItem(label, key)
        saved = settings.value("browser/preferred", "")
        index = self.browser_choice.findData(saved)
        self.browser_choice.setCurrentIndex(max(0, index))
        layout.addRow("Браузер для команд:", self.browser_choice)
        note = QLabel("Настройка применяется к командам «открой браузер» и «открой YouTube». Явное указание браузера в команде имеет приоритет.")
        note.setWordWrap(True)
        layout.addRow(note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def save(self) -> None:
        settings = QSettings("OutMonLaws", "JARVIS-PC")
        settings.setValue("browser/preferred", self.browser_choice.currentData() or "")
        settings.sync()
        self.accept()


class MicrophoneSettingsDialog(QDialog):
    """Select and test the input device used by offline voice recognition."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки микрофона")
        self.setMinimumWidth(520)
        self.settings = QSettings("OutMonLaws", "JARVIS-PC")
        layout = QFormLayout(self)
        self.device_choice = QComboBox()
        self.device_choice.setMinimumContentsLength(38)
        self.status = QLabel("Выберите устройство ввода.")
        self.status.setWordWrap(True)
        self.refresh_devices()
        layout.addRow("Устройство ввода:", self.device_choice)
        layout.addRow("Состояние:", self.status)
        refresh = QPushButton("ОБНОВИТЬ СПИСОК")
        refresh.clicked.connect(self.refresh_devices)
        test = QPushButton("ПРОВЕРИТЬ МИКРОФОН")
        test.clicked.connect(self.test_device)
        row = QHBoxLayout()
        row.addWidget(refresh)
        row.addWidget(test)
        layout.addRow(row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def refresh_devices(self) -> None:
        self.device_choice.clear()
        self.device_choice.addItem("Системное устройство по умолчанию", "")
        try:
            import sounddevice as sd
            devices = sd.query_devices()
            for index, device in enumerate(devices):
                if int(device.get("max_input_channels", 0)) > 0:
                    name = str(device.get("name", f"Устройство {index}"))
                    self.device_choice.addItem(
                        f"{name}  (входов: {device['max_input_channels']}, ID: {index})",
                        name,
                    )
            saved = str(self.settings.value("audio/input_device", "") or "")
            selected = self.device_choice.findData(saved)
            self.device_choice.setCurrentIndex(max(0, selected))
            self.status.setText(
                f"Найдено устройств ввода: {self.device_choice.count() - 1}."
            )
        except Exception as exc:
            self.status.setText(f"Не удалось получить список устройств: {exc}")

    def test_device(self) -> None:
        try:
            import sounddevice as sd
            name = self.device_choice.currentData()
            devices = sd.query_devices()
            device_index = None
            if name:
                device_index = next(
                    (i for i, item in enumerate(devices)
                     if item.get("name") == name and item.get("max_input_channels", 0) > 0),
                    None,
                )
                if device_index is None:
                    raise RuntimeError("Выбранное устройство больше не найдено.")
            with sd.RawInputStream(
                device=device_index, samplerate=16_000, blocksize=2_000,
                dtype="int16", channels=1,
            ) as stream:
                audio, overflowed = stream.read(2_000)
            if overflowed:
                self.status.setText("Микрофон открылся, но возникла перегрузка аудиопотока. Проверьте драйвер.")
            elif not any(audio):
                self.status.setText("Поток открыт, но сигнал очень тихий или отсутствует. Проверьте mute и уровень микрофона.")
            else:
                self.status.setText("Микрофон открылся и передаёт аудиоданные.")
        except Exception as exc:
            self.status.setText(f"Проверка не пройдена: {exc}")

    def save(self) -> None:
        self.settings.setValue("audio/input_device", self.device_choice.currentData() or "")
        self.settings.sync()
        self.accept()


class JarvisSettingsDialog(QDialog):
    """Centralized entry point for all assistant configuration."""

    def __init__(self, parent: "JarvisWindow") -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки J.A.R.V.I.S")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        title = QLabel("НАСТРОЙКИ J.A.R.V.I.S")
        title.setStyleSheet("font-size: 19px; font-weight: 600; color: #9bd6ff;")
        subtitle = QLabel("Все параметры ассистента собраны в одном месте.")
        subtitle.setStyleSheet("color: #91a9c0;")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        sections = [
            ("МИКРОФОН", "Выбор устройства ввода и проверка аудиосигнала", parent.open_microphone_settings),
            ("БРАУЗЕР", "Выбор браузера, который будет открывать J.A.R.V.I.S", parent.open_browser_settings),
            ("ПОДКЛЮЧЕНИЯ", "Настройка GitHub, Gmail и Google Calendar", parent.open_integrations),
            ("ПЛАГИНЫ", "Установка .jarvisplugin, просмотр и удаление установленных плагинов", parent.open_plugins),
        ]
        for heading, description, callback in sections:
            button = QPushButton(heading)
            button.setStyleSheet(
                "QPushButton { background: #14283a; color: #bce7ff; border: 1px solid #347eae; "
                "border-radius: 9px; padding: 11px 16px; font-weight: 600; text-align: left; }"
                "QPushButton:hover { background: #204d6b; }"
            )
            detail = QLabel(description)
            detail.setStyleSheet("color: #91a9c0; font-size: 11px; padding-left: 5px;")
            button.clicked.connect(callback)
            layout.addWidget(button)
            layout.addWidget(detail)

        close_button = QPushButton("ЗАКРЫТЬ")
        close_button.clicked.connect(self.accept)
        layout.addWidget(close_button)


class JarvisWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("J.A.R.V.I.S")
        icon_path = Path(__file__).resolve().parent / "assets" / "jarvis-pc.ico"
        if icon_path.is_file():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1180, 900)
        self.setMinimumSize(760, 680)
        self.router = CommandRouter()
        self.router.preferred_browser = str(QSettings('OutMonLaws', 'JARVIS-PC').value('browser/preferred', '') or '')
        self.plugin_manager = PluginManager()
        self.setAcceptDrops(True)
        self.monitor = SystemMonitor()
        self.speech = SpeechOutput()
        self.listener: WakeWordWorker | None = None
        self.integration_worker: IntegrationWorker | None = None
        self.active_voice_dialog: QDialog | None = None
        self.active_voice_kind: str | None = None
        self.ping_worker = PingWorker(self)
        self._closing = False
        record_first_launch()

        root = QWidget(self)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)

        title = QLabel("J.A.R.V.I.S")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 30px; font-weight: 600; color: #9bd6ff;")
        self.status = QLabel("SYSTEM STARTING  •  OFFLINE MODE")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet("font-size: 11px; letter-spacing: 2px; color: #91a9c0;")
        self.core = CoreWidget(self)
        self.core.setFixedSize(240, 240)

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
            ("CPU", "— %"), ("RAM", "— %"), ("DOWNLOAD", "— Mbps"), ("UPLOAD", "— Mbps"),
            ("PING", "— ms"), ("JARVIS RAM", "— MB")
        ]):
            tile = QWidget(root)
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

        self.settings_button = QPushButton("НАСТРОЙКИ J.A.R.V.I.S")
        self.settings_button.clicked.connect(self.open_settings)
        self.settings_button.setStyleSheet(
            "QPushButton { background: #173b55; color: #d8f1ff; border: 1px solid #4a9acb; "
            "border-radius: 9px; padding: 12px 16px; font-weight: 700; }"
            "QPushButton:hover { background: #205778; }"
        )

        self.listener_button = QPushButton("ОСТАНОВИТЬ ПРОСЛУШИВАНИЕ")
        self.listener_button.clicked.connect(self.toggle_listener)
        self.listener_button.setStyleSheet(
            "QPushButton { background: #16344a; color: #bce7ff; border: 1px solid #347eae; "
            "border-radius: 9px; padding: 10px 16px; font-weight: 600; }"
            "QPushButton:hover { background: #204d6b; }"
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
        layout.addWidget(self.settings_button)
        layout.addWidget(self.listener_button)
        layout.addWidget(terminal_title)
        layout.addWidget(self.terminal)
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidget(root)
        self.setCentralWidget(scroll_area)
        self.setStyleSheet("QMainWindow, QWidget { background: #0b1420; }")
        self.log("Система запущена. Локальные команды готовы.")
        self.log("Ожидание ключевого слова «Джарвис» запускается автоматически.")
        self.log("В режиме ожидания распознаватель ограничен ключевым словом.")

        self.metrics_timer = QTimer(self)
        self.metrics_timer.timeout.connect(self.update_metrics)
        self.metrics_timer.start(1000)
        self.update_metrics()
        self.ping_worker.latency_updated.connect(self.update_ping)
        self.ping_worker.start()
        QTimer.singleShot(0, self.showMaximized)
        QTimer.singleShot(900, self.start_listener)

    def open_settings(self) -> None:
        JarvisSettingsDialog(self).exec()

    def open_plugins(self) -> None:
        PluginsDialog(self.plugin_manager, self).exec()

    def dragEnterEvent(self, event) -> None:
        if any(url.toLocalFile().lower().endswith(".jarvisplugin") for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = [
            url.toLocalFile() for url in event.mimeData().urls()
            if url.toLocalFile().lower().endswith(".jarvisplugin")
        ]
        if paths:
            PluginsDialog(self.plugin_manager, self).install_package(paths[0])
            event.acceptProposedAction()

    def open_browser_settings(self) -> None:
        dialog = BrowserSettingsDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.router.preferred_browser = str(
                QSettings("OutMonLaws", "JARVIS-PC").value("browser/preferred", "") or ""
            )
            selected = self.router.preferred_browser
            label = browser_control.BROWSER_NAMES.get(selected, "системный браузер")
            self.log(f"Предпочитаемый браузер: {label}.")

    def open_integrations(self) -> None:
        dialog = IntegrationsDialog(self)
        dialog.exec()

    def open_microphone_settings(self) -> None:
        was_running = self.listener is not None and self.listener.isRunning()
        if was_running:
            self.stop_listener()
        dialog = MicrophoneSettingsDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = str(QSettings('OutMonLaws', 'JARVIS-PC').value('audio/input_device', '') or '')
            self.log(f"Выбран микрофон: {selected or 'системный по умолчанию'}.")
        if was_running:
            self.start_listener()

    def update_metrics(self) -> None:
        snapshot = self.monitor.sample()
        self.metric_values["CPU"].setText(f"{snapshot.cpu_percent:.0f} %")
        self.metric_values["RAM"].setText(
            f"{snapshot.ram_percent:.0f} %  ·  {snapshot.ram_used_mb:,} / "
            f"{snapshot.ram_total_mb:,} MB"
        )
        self.metric_values["DOWNLOAD"].setText(f"{snapshot.download_mbps:.2f} Mbps")
        self.metric_values["UPLOAD"].setText(f"{snapshot.upload_mbps:.2f} Mbps")
        self.metric_values["JARVIS RAM"].setText(f"{snapshot.process_rss_mb:,} MB")

    def update_ping(self, latency: float) -> None:
        self.metric_values["PING"].setText(
            "OFFLINE" if latency < 0 else f"{latency:.0f} ms"
        )

    def toggle_core(self) -> None:
        active = not self.core.active
        self.core.set_active(active)
        if active:
            self.core_button.setText("ДЕАКТИВИРОВАТЬ ЯДРО")
            self.log("Ядро активировано вручную.")
        else:
            self.core_button.setText("АКТИВИРОВАТЬ ЯДРО")
            self.log("Ядро переведено в режим ожидания.")
        self.status.setText("CORE ACTIVE  •  WAKE WORD LISTENER" if active
                            else "SYSTEM STANDBY  •  WAKE WORD LISTENER")

    def start_listener(self) -> None:
        if self.listener is not None and self.listener.isRunning():
            return
        device_name = str(QSettings('OutMonLaws', 'JARVIS-PC').value('audio/input_device', '') or '')
        self.listener = WakeWordWorker(self.speech.speaking_event, device_name, self)
        self.listener.event_received.connect(self.on_listener_event)
        self.listener.failed.connect(self.on_listener_failed)
        self.listener.finished.connect(self.on_listener_finished)
        self.listener.start()
        self.listener_button.setText("ОСТАНОВИТЬ ПРОСЛУШИВАНИЕ")
        self.log("Постоянное прослушивание запущено.")

    def stop_listener(self) -> None:
        if self.listener is not None and self.listener.isRunning():
            self.listener.stop()
            self.listener.wait(2500)
        self.listener_button.setText("ВКЛЮЧИТЬ ПРОСЛУШИВАНИЕ")
        self.status.setText("MICROPHONE OFF  •  LOCAL COMMANDS READY")
        self.log("Прослушивание остановлено пользователем.")

    def toggle_listener(self) -> None:
        if self.listener is not None and self.listener.isRunning():
            self.stop_listener()
        else:
            self.start_listener()

    def on_listener_event(self, event: str, value: str) -> None:
        if event == "wake":
            self.status.setText("JARVIS ACTIVE  •  LISTENING FOR COMMAND")
            self.log("Ключевое слово обнаружено. Слушаю команду.")
            self.speech.speak("Слушаю, сэр.")
        elif event == "command":
            self.log(f"Распознано: {value}")
            self.command_input.setText(value)
            self.run_command()
            self.status.setText("SYSTEM STANDBY  •  WAITING FOR JARVIS")
        elif event == "empty":
            self.log(value)
            self.status.setText("SYSTEM STANDBY  •  WAITING FOR JARVIS")
        elif event == "timeout":
            self.log(f"{value} Возврат в режим ожидания.")
            self.status.setText("SYSTEM STANDBY  •  WAITING FOR JARVIS")
        elif event == "audio_error":
            self.status.setText("MICROPHONE RECOVERY  •  RETRYING")
            self.log(f"Микрофон: {value} Повторное подключение через несколько секунд.")

    def on_listener_failed(self, error: str) -> None:
        self.status.setText("VOICE LISTENER UNAVAILABLE")
        self.listener_button.setText("ПОВТОРИТЬ ЗАПУСК ПРОСЛУШИВАНИЯ")
        self.log(f"Голосовой модуль: {error}")

    def on_listener_finished(self) -> None:
        if self.listener is not None and self.listener.stop_event.is_set():
            self.listener_button.setText("ВКЛЮЧИТЬ ПРОСЛУШИВАНИЕ")

    def run_command(self) -> None:
        command = self.command_input.text().strip()
        if not command:
            return
        if self.active_voice_dialog is not None and self.active_voice_kind is not None:
            if is_voice_draft_cancel_command(command):
                self.active_voice_dialog.reject()
                self.log("Голосовая отмена черновика.")
                self.speech.speak("Черновик отменён, сэр.")
                self.command_input.clear()
                return
            parsed = parse_voice_draft_command(command, self.active_voice_kind)
            if parsed is not None:
                field, value = parsed
                dialog = self.active_voice_dialog
                if self.active_voice_kind == "email":
                    if field == "recipient":
                        dialog.recipient.setText(value)
                    elif field == "subject":
                        dialog.subject.setText(value)
                    elif field == "body":
                        dialog.body.setPlainText(value)
                else:
                    if field == "summary":
                        dialog.summary.setText(value)
                    elif field == "description":
                        dialog.description.setPlainText(value)
                    elif field in {"start", "end"}:
                        parsed_time = parse_voice_datetime(value)
                        if parsed_time is None:
                            self.speech.speak("Не распознал дату. Произнесите день, месяц, год, часы и минуты.")
                            self.log(f"Не удалось распознать дату для поля {field}; значение скрыто.")
                            return
                        getattr(dialog, field).setDateTime(QDateTime(parsed_time))
                self.log(f"Голосом заполнено поле: {field}.")
                self.speech.speak("Поле заполнено, сэр.")
                return
            self.log("Команда черновика не распознана; содержимое скрыто.")
            self.speech.speak("Сэр, команда не распознана как поле черновика. Скажите получатель, тему или текст.")
            return
        self.log(f"> {command}")
        try:
            sequence_response = self.router.handle_sequence(command)
        except Exception as exc:
            response = f"Ошибка обработки команды: {exc}"
            self.log(response)
            self.command_input.clear()
            return
        if sequence_response is not None:
            self.log(sequence_response)
            self.speech.speak(sequence_response)
            self.command_input.clear()
            return
        action = integration_action_for(command)
        if action in {"compose_mail", "compose_event"}:
            self.open_write_dialog(action)
            self.command_input.clear()
            return
        if action:
            if self.integration_worker is not None and self.integration_worker.isRunning():
                response = "Сэр, предыдущий запрос к подключённому сервису ещё выполняется."
                self.log(response)
                self.speech.speak(response)
                return
            self.command_input.clear()
            self.status.setText("CONNECTING SERVICES  •  PLEASE WAIT")
            self.log("Обращаюсь к подключённому сервису…")
            self.integration_worker = IntegrationWorker(action, parent=self)
            self.integration_worker.completed.connect(self.on_integration_completed)
            self.integration_worker.failed.connect(self.on_integration_failed)
            self.integration_worker.start()
            return
        plugin_response = self.plugin_manager.handle(command)
        if plugin_response is not None:
            self.log(plugin_response)
            self.speech.speak(plugin_response)
            self.command_input.clear()
            return
        try:
            response = self.router.handle(command)
        except Exception as exc:
            response = f"Ошибка выполнения команды: {exc}"
        self.log(response)
        self.speech.speak(response)
        self.command_input.clear()

    def open_write_dialog(self, action: str) -> None:
        if self.integration_worker is not None and self.integration_worker.isRunning():
            QMessageBox.information(self, "J.A.R.V.I.S", "Дождитесь завершения предыдущего запроса.")
            return
        try:
            google_connected = integrations.is_connected("google")
        except integrations.IntegrationError as exc:
            QMessageBox.critical(self, "Google", str(exc))
            return
        if not google_connected:
            QMessageBox.warning(self, "Google", "Сначала подключите Gmail и Calendar в настройках.")
            return

        if action == "compose_mail":
            dialog = EmailComposerDialog(self)
            self.active_voice_dialog = dialog
            self.active_voice_kind = "email"
            self.log("Голосовой ввод письма активен. Скажите: получатель, тема, текст. Для каждого поля снова произнесите «Джарвис».")
            self.speech.speak("Продиктуйте получателя, тему и текст. Перед отправкой я покажу черновик.")
            try:
                dialog_result = dialog.exec()
            finally:
                self.active_voice_dialog = None
                self.active_voice_kind = None
            if dialog_result != QDialog.DialogCode.Accepted:
                self.log("Создание письма отменено.")
                return
            payload = dialog.payload()
            if (
                not payload["recipient"] or "@" not in payload["recipient"]
                or not payload["subject"] or not payload["body"]
            ):
                QMessageBox.warning(
                    self, "Gmail", "Заполните корректного получателя, тему и текст письма."
                )
                return
            preview = (
                f"Получатель: {payload['recipient']}\n"
                f"Тема: {payload['subject']}\n\n{payload['body']}"
            )
            answer = QMessageBox.question(
                self, "Подтвердите отправку",
                "J.A.R.V.I.S отправит это письмо через Gmail:\n\n" + preview,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.log("Отправка письма отменена пользователем.")
                return
            worker_action = "send_mail"
        else:
            dialog = CalendarEventDialog(self)
            self.active_voice_dialog = dialog
            self.active_voice_kind = "event"
            self.log("Голосовой ввод события активен. Скажите название, начало, окончание и описание. Для каждого поля снова произнесите «Джарвис».")
            self.speech.speak("Продиктуйте название, начало и окончание в формате день месяц год, часы и минуты, затем описание.")
            try:
                dialog_result = dialog.exec()
            finally:
                self.active_voice_dialog = None
                self.active_voice_kind = None
            if dialog_result != QDialog.DialogCode.Accepted:
                self.log("Создание события отменено.")
                return
            payload = dialog.payload()
            if not payload["summary"] or payload["end"] <= payload["start"]:
                QMessageBox.warning(self, "Google Calendar", "Укажите название и корректный интервал времени.")
                return
            preview = (
                f"Событие: {payload['summary']}\n"
                f"Начало: {payload['start']}\nОкончание: {payload['end']}\n"
                f"Описание: {payload['description'] or '—'}"
            )
            answer = QMessageBox.question(
                self, "Подтвердите создание события",
                "J.A.R.V.I.S добавит это событие в основной календарь:\n\n" + preview,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.log("Создание события отменено пользователем.")
                return
            worker_action = "create_event"

        self.status.setText("UPDATING GOOGLE SERVICES  •  PLEASE WAIT")
        self.log("Действие подтверждено пользователем. Выполняю запрос…")
        self.integration_worker = IntegrationWorker(worker_action, payload, self)
        self.integration_worker.completed.connect(self.on_integration_completed)
        self.integration_worker.failed.connect(self.on_integration_failed)
        self.integration_worker.start()

    def on_integration_completed(self, title: str, message: str) -> None:
        self.status.setText("SYSTEM STANDBY  •  WAITING FOR JARVIS")
        self.log(f"{title}:\n{message}")
        self.speech.speak(f"{title}. Данные получены. Подробности отображены в журнале.")
        QMessageBox.information(self, title, message)

    def on_integration_failed(self, error: str) -> None:
        self.status.setText("SYSTEM STANDBY  •  WAITING FOR JARVIS")
        self.log(f"Ошибка подключения: {error}")
        self.speech.speak(error)
        QMessageBox.warning(self, "Ошибка подключения", error)

    def closeEvent(self, event) -> None:
        if self._closing:
            event.accept()
            return

        workers = [
            worker for worker in (self.listener, self.ping_worker, self.integration_worker)
            if worker is not None and worker.isRunning()
        ]
        if self.listener is not None:
            self.listener.stop()
        self.ping_worker.stop()

        if workers:
            # Never destroy a running QThread. Audio reads and network requests
            # may outlive a short UI shutdown timeout, so finish asynchronously.
            self._closing = True
            self.status.setText("SHUTTING DOWN  •  WAITING FOR BACKGROUND TASKS")
            self.setEnabled(False)
            event.ignore()
            for worker in workers:
                worker.finished.connect(self._finish_close)
            # Cover a worker that exited between the initial check and signal hookup.
            self._finish_close()
            return

        event.accept()

    def _finish_close(self) -> None:
        workers = (self.listener, self.ping_worker, self.integration_worker)
        if any(worker is not None and worker.isRunning() for worker in workers):
            return
        self._closing = False
        self.close()

    def log(self, message: str) -> None:
        timestamp = datetime.now().astimezone().strftime("%H:%M:%S")
        self.terminal.append(f"[{timestamp}] {message}")


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("J.A.R.V.I.S")
    window = JarvisWindow()
    window.show()
    sys.exit(app.exec())
