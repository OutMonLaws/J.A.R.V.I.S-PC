"""Allow-listed local commands. No arbitrary shell execution is permitted."""

from __future__ import annotations

import platform
import subprocess
from datetime import datetime


class CommandRouter:
    """Routes a small set of explicit commands to safe local handlers."""

    def handle(self, command: str) -> str:
        normalized = " ".join(command.casefold().strip().split())
        if not normalized:
            return "Команда не распознана: поле пустое."

        if normalized in {"помощь", "что ты умеешь", "help"}:
            return (
                "Доступно офлайн: «открой блокнот», «открой калькулятор», "
                "«время», «состояние системы»."
            )

        if normalized in {"время", "сколько времени", "который час"}:
            return f"Локальное время: {datetime.now().astimezone():%H:%M:%S}."

        if normalized in {"состояние системы", "статус системы", "информация о системе"}:
            return f"Система: {platform.system()} {platform.release()} | Архитектура: {platform.machine()}."

        if normalized in {"открой блокнот", "запусти блокнот"}:
            return self._launch("notepad.exe", "Запускаю Блокнот.")

        if normalized in {"открой калькулятор", "запусти калькулятор"}:
            return self._launch("calc.exe", "Запускаю Калькулятор.")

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
