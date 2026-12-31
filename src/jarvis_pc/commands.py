"""Allow-listed local commands. No arbitrary shell execution is permitted."""

from __future__ import annotations

import os
import platform
import re
import subprocess
import webbrowser
from datetime import datetime
from pathlib import Path

from jarvis_pc import browser_control


class CommandRouter:
    """Routes a small set of explicit commands to safe local handlers."""

    def __init__(self) -> None:
        # The GUI loads the persisted preference from QSettings at startup.
        # Keep the router safe and usable in standalone/offline contexts too.
        self.preferred_browser: str = ""

    def handle(self, command: str) -> str:
        """Execute one allow-listed command."""
        raw_normalized = " ".join(command.strip().split())
        normalized = raw_normalized.casefold()
        if not normalized:
            return "Команда не распознана: поле пустое."

        if normalized in {"помощь", "что ты умеешь", "help"}:
            return (
                "Доступно офлайн: «открой блокнот», «открой калькулятор», "
                "«открой проводник», «открой загрузки», «открой браузер», "
                "«открой настройки», «открой Chrome», «открой Яндекс», «открой DuckDuckGo», «открой сайт example.com», «найди в интернете ...», «найди на странице ...», «введи текст ...», «список браузеров», «дата», «время», «состояние системы». "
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

        browser_aliases = {
            "chrome": "chrome", "хроме": "chrome", "google chrome": "chrome",
            "google chrome браузере": "chrome", "гугл хром": "chrome",
            "гугл хроме": "chrome", "хром": "chrome", "yandex": "yandex",
            "яндекс": "yandex", "яндекс браузер": "yandex",
            "яндекс браузере": "yandex", "duckduckgo": "duckduckgo",
            "duck duck go": "duckduckgo", "дакдакго": "duckduckgo",
            "дак дак го": "duckduckgo",
        }
        for phrase, browser_key in browser_aliases.items():
            if normalized in {f"открой {phrase}", f"запусти {phrase}", f"открой {phrase} браузер"}:
                return browser_control.launch_browser(browser_key)
            for site in ("youtube", "ютуб"):
                if normalized in {
                    f"открой {site} в {phrase}",
                    f"открой {site} в {phrase} браузере",
                    f"запусти {site} в {phrase}",
                    f"запусти {site} в {phrase} браузере",
                }:
                    return browser_control.launch_browser(browser_key, "https://www.youtube.com/")

        if normalized in {"какие браузеры установлены", "покажи браузеры", "список браузеров"}:
            found = browser_control.installed_browsers()
            if not found:
                return "Не удалось обнаружить поддерживаемые браузеры: Chrome, Яндекс и DuckDuckGo."
            labels = [browser_control.BROWSER_NAMES[key] for key in found]
            return "Обнаружены браузеры: " + ", ".join(labels) + "."

        if normalized in {"открой youtube", "открой ютуб", "запусти youtube", "запусти ютуб"}:
            if self.preferred_browser:
                return browser_control.launch_browser(self.preferred_browser, "https://www.youtube.com/")
            try:
                webbrowser.open("https://www.youtube.com/")
            except Exception as exc:
                return f"Не удалось открыть YouTube: {exc}"
            return "Открываю YouTube."


        page_find = re.fullmatch(r"найди на странице\s+(.+)", raw_normalized, re.IGNORECASE)
        if page_find:
            if not self.preferred_browser:
                return "Сначала выберите браузер в настройках J.A.R.V.I.S."
            return browser_control.control_browser(
                self.preferred_browser, "find_text", page_find.group(1)
            )

        text_entry = re.fullmatch(r"введи текст\s+(.+)", raw_normalized, re.IGNORECASE)
        if text_entry:
            if not self.preferred_browser:
                return "Сначала выберите браузер в настройках J.A.R.V.I.S."
            return browser_control.control_browser(
                self.preferred_browser, "type_text", text_entry.group(1)
            )

        browser_actions = {
            "назад": "back", "вернись назад": "back", "предыдущая страница": "back",
            "вперёд": "forward", "вперед": "forward", "следующая страница": "forward",
            "обнови страницу": "reload", "перезагрузи страницу": "reload",
            "новая вкладка": "new_tab", "открой новую вкладку": "new_tab",
            "закрой вкладку": "close_tab", "закрой текущую вкладку": "close_tab",
            "следующая вкладка": "next_tab", "переключи вкладку": "next_tab",
            "предыдущая вкладка": "previous_tab",
            "найди на странице": "find",
            "прокрути вниз": "scroll_down", "прокрути вверх": "scroll_up",
            "в начало страницы": "top", "в конец страницы": "bottom",
        }
        if normalized in browser_actions:
            if not self.preferred_browser:
                return "Сначала выберите браузер в настройках J.A.R.V.I.S."
            return browser_control.control_browser(
                self.preferred_browser, browser_actions[normalized]
            )

        direct_url = re.fullmatch(r"открой\s+(https?://\S+)", raw_normalized, re.IGNORECASE)
        if direct_url:
            return browser_control.open_destination(self.preferred_browser, direct_url.group(1))

        site_match = re.fullmatch(r"открой\s+сайт\s+(.+)", raw_normalized, re.IGNORECASE)
        if site_match:
            return browser_control.open_destination(self.preferred_browser, site_match.group(1))

        search_match = re.fullmatch(
            r"(?:найди\s+в\s+интернете|поищи\s+в\s+интернете|загугли)\s+(.+)",
            raw_normalized,
            re.IGNORECASE,
        )
        if search_match:
            return browser_control.search_web(self.preferred_browser, search_match.group(1))

        if normalized in {"найди случайное видео на youtube", "покажи случайное видео на youtube", "найди случайное видео на ютубе", "покажи случайное видео на ютубе"}:
            try:
                webbrowser.open("https://www.youtube.com/results?search_query=random+video")
            except Exception as exc:
                return f"Не удалось открыть поиск YouTube: {exc}"
            return "Открыл результаты поиска случайного видео. Выберите ролик для воспроизведения."

        if normalized in {"открой браузер", "запусти браузер"}:
            if self.preferred_browser:
                return browser_control.launch_browser(self.preferred_browser)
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

    def handle_sequence(self, command: str) -> str | None:
        """Run a bounded chain of allow-listed commands in order; stop on first failure."""
        import re

        if not isinstance(command, str) or len(command) > 2_000:
            return "Цепочка слишком длинная или имеет неверный формат."

        # Split punctuation and spoken connectors independently. In particular,
        # a comma must not consume the whitespace needed by the next connector.
        separator = r"\s*(?:,|(?<!\w)(?:затем|потом|после\s+этого)(?!\w))\s*"
        parts = [part.strip(" .") for part in re.split(separator, command, flags=re.IGNORECASE)]
        parts = [part for part in parts if part]
        if len(parts) < 2:
            return None
        if len(parts) > 8:
            return "В одной цепочке допускается не более 8 действий."

        results: list[str] = []
        for index, part in enumerate(parts, start=1):
            result = self.handle(part)
            if result.startswith(("Неизвестная команда", "Не удалось", "Эта команда доступна")):
                return (
                    f"Цепочка остановлена на шаге {index} из {len(parts)}: «{part}». "
                    f"{result} Уже выполнено: {index - 1} шаг(а/ов)."
                )
            results.append(f"{index}. {result}")
        return "Цепочка выполнена по порядку:\n" + "\n".join(results)

    @staticmethod
    def _system_executable(name: str) -> str:
        """Resolve trusted Windows tools by absolute path, never via PATH/CWD."""
        windows_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        return str(windows_root / "System32" / name)

    @staticmethod
    def _launch(executable: str, response: str) -> str:
        if platform.system() != "Windows":
            return "Эта команда доступна только в Windows 11."
        trusted_path = CommandRouter._system_executable(executable)
        if not Path(trusted_path).is_file():
            return f"Системное приложение не найдено: {trusted_path}"
        try:
            subprocess.Popen([trusted_path], shell=False, close_fds=True)
        except OSError as exc:
            return f"Не удалось запустить приложение: {exc}"
        return response

    @staticmethod
    def _open_path(path: Path, response: str) -> str:
        if platform.system() != "Windows":
            return "Эта команда доступна только в Windows 11."
        if not path.is_dir():
            return f"Папка не найдена: {path}"
        explorer = CommandRouter._system_executable("explorer.exe")
        if not Path(explorer).is_file():
            return "Не найден системный Проводник Windows."
        try:
            subprocess.Popen([explorer, str(path)], shell=False, close_fds=True)
        except OSError as exc:
            return f"Не удалось открыть папку: {exc}"
        return response
