"""Allow-listed local commands. No arbitrary shell execution is permitted."""

from __future__ import annotations

import os
import platform
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path


class CommandRouter:
    """Routes a small set of explicit commands to safe local handlers."""

    def handle(self, command: str) -> str:
        normalized = " ".join(command.casefold().strip().split())
        if not normalized:
            return "Команда не распознана: поле пустое."

        if normalized in {"помощь", "что ты умеешь", "help"}:
            return (
                "Доступно офлайн: «открой блокнот», «открой калькулятор», "
                "«открой проводник», «открой загрузки», «открой браузер», "
                "«открой настройки», «дата», «время», «состояние системы». "
                "При подключённом Google доступны: «проверь почту», «расписание», "
                "«отправить письмо», «создать событие»; для отправки и создания "
                "J.A.R.V.I.S запросит подтверждение."
            )

        if normalized in {"время", "сколько времени", "который час"}:
            return f"Локальное время: {datetime.now().astimezone():%H:%M:%S}."

        if normalized in {"дата", "какое сегодня число", "сегодняшняя дата"}:
            return f"Сегодня: {datetime.now().astimezone():%d.%m.%Y}."

        if normalized in {"состояние системы", "статус системы", "информация о системе"}:
            return (
                f"Система: {platform.system()} {platform.release()} | "
                f"Архитектура: {platform.machine()}."
            )

        if normalized in {"открой блокнот", "запусти блокнот"}:
            return self._launch("notepad.exe", "Запускаю Блокнот.")

        if normalized in {"открой калькулятор", "запусти калькулятор"}:
            return self._launch("calc.exe", "Запускаю Калькулятор.")

        if normalized in {"открой проводник", "запусти проводник"}:
            return self._launch("explorer.exe", "Открываю Проводник.")

        if normalized in {"открой загрузки", "открой папку загрузки"}:
            return self._open_path(Path.home() / "Downloads", "Открываю папку «Загрузки».")

        if normalized in {"открой браузер", "запусти браузер"}:
            if platform.system() != "Windows":
                return "Эта команда доступна только в Windows 11."
            try:
                webbrowser.open("about:blank")
            except Exception as exc:
                return f"Не удалось открыть браузер: {exc}"
            return "Открываю браузер."

        if normalized in {"открой настройки", "открой параметры windows"}:
            if platform.system() != "Windows":
                return "Эта команда доступна только в Windows 11."
            try:
                os.startfile("ms-settings:")  # type: ignore[attr-defined]
            except OSError as exc:
                return f"Не удалось открыть настройки Windows: {exc}"
            return "Открываю параметры Windows."

        return "Неизвестная команда. Скажите «помощь», чтобы увидеть список доступных команд."

    @staticmethod
    def _launch(executable: str, response: str) -> str:
        if platform.system() != "Windows":
            return "Эта команда доступна только в Windows 11."
        try:
            subprocess.Popen([executable], shell=False)
        except OSError as exc:
            return f"Не удалось запустить приложение: {exc}"
        return response

    @staticmethod
    def _open_path(path: Path, response: str) -> str:
        if platform.system() != "Windows":
            return "Эта команда доступна только в Windows 11."
        if not path.is_dir():
            return f"Папка не найдена: {path}"
        try:
            subprocess.Popen(["explorer.exe", str(path)], shell=False)
        except OSError as exc:
            return f"Не удалось открыть папку: {exc}"
        return response
