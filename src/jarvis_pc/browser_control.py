"""Safe discovery and launching for the initially supported Windows browsers."""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse


BROWSER_NAMES = {
    "chrome": "Google Chrome",
    "yandex": "Яндекс Браузер",
    "duckduckgo": "DuckDuckGo",
}

_EXECUTABLES = {
    "chrome": "chrome.exe",
    "yandex": "browser.exe",
    "duckduckgo": "DuckDuckGo.exe",
}


def _registry_candidates(browser: str) -> Iterable[Path]:
    if platform.system() != "Windows":
        return ()
    try:
        import winreg
    except ImportError:
        return ()

    paths: list[Path] = []
    subkeys = (
        rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{_EXECUTABLES[browser]}",
        rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{_EXECUTABLES[browser]}",
    )
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in subkeys:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    value, _ = winreg.QueryValueEx(key, "")
                if isinstance(value, str) and value.strip():
                    paths.append(Path(value.strip().strip('"')))
            except OSError:
                continue
    return paths


def _known_candidates(browser: str) -> Iterable[Path]:
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
    program_files_x86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    if browser == "chrome":
        return (
            local / "Google/Chrome/Application/chrome.exe",
            program_files / "Google/Chrome/Application/chrome.exe",
            program_files_x86 / "Google/Chrome/Application/chrome.exe",
        )
    if browser == "yandex":
        return (
            local / "Yandex/YandexBrowser/Application/browser.exe",
            program_files / "Yandex/YandexBrowser/Application/browser.exe",
            program_files_x86 / "Yandex/YandexBrowser/Application/browser.exe",
        )
    return (
        local / "Programs/DuckDuckGo/DuckDuckGo.exe",
        local / "DuckDuckGo/DuckDuckGo.exe",
        program_files / "DuckDuckGo/DuckDuckGo.exe",
        program_files_x86 / "DuckDuckGo/DuckDuckGo.exe",
    )


def find_browser(browser: str) -> Path | None:
    """Return an existing executable for a supported browser, if discoverable."""
    key = browser.casefold().strip()
    if key not in BROWSER_NAMES:
        raise ValueError(f"Неподдерживаемый браузер: {browser}")
    if platform.system() != "Windows":
        return None
    seen: set[str] = set()
    for candidate in (*_registry_candidates(key), *_known_candidates(key)):
        normalized = os.path.normcase(str(candidate))
        if normalized in seen:
            continue
        seen.add(normalized)
        if candidate.is_file():
            return candidate
    return None


def installed_browsers() -> dict[str, Path]:
    """Return only supported browsers that can be resolved to an executable."""
    found: dict[str, Path] = {}
    for key in BROWSER_NAMES:
        executable = find_browser(key)
        if executable is not None:
            found[key] = executable
    return found


def launch_browser(browser: str, url: str = "about:blank") -> str:
    """Launch a supported browser with a validated HTTP(S) URL or blank page."""
    key = browser.casefold().strip()
    if key not in BROWSER_NAMES:
        return f"Браузер «{browser}» пока не поддерживается."
    if url != "about:blank":
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return "Разрешены только корректные HTTP- и HTTPS-адреса."
    if platform.system() != "Windows":
        return "Выбор браузера доступен только в Windows 11."
    executable = find_browser(key)
    if executable is None:
        return f"{BROWSER_NAMES[key]} не найден. Проверьте, установлен ли браузер."
    try:
        subprocess.Popen(
            [str(executable), url],
            shell=False,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return f"Не удалось запустить {BROWSER_NAMES[key]}."
    return f"Запускаю {BROWSER_NAMES[key]}."


def open_destination(browser: str, destination: str) -> str:
    """Open a validated web address, or search for a phrase, in the chosen browser."""
    from urllib.parse import quote_plus

    value = destination.strip()
    if not value:
        return "Укажите адрес сайта или поисковый запрос."
    if len(value) > 2_000:
        return "Адрес или поисковый запрос слишком длинный."
    if any(ord(char) < 32 for char in value):
        return "Адрес содержит недопустимые управляющие символы."

    if any(char.isspace() for char in value):
        url = _search_url(browser, value)
    else:
        candidate = value if "://" in value else "https://" + value
        parsed = urlparse(candidate)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return "Разрешены только корректные HTTP- и HTTPS-адреса без данных авторизации."
        try:
            _ = parsed.port
        except ValueError:
            return "В адресе указан некорректный порт."
        url = candidate

    if browser:
        return launch_browser(browser, url)
    try:
        import webbrowser
        if webbrowser.open(url):
            return "Открываю: " + url
        return "Windows не подтвердил запуск браузера."
    except Exception:
        return "Не удалось открыть страницу в браузере."


def _search_url(browser: str, query: str) -> str:
    """Build a search URL for the selected browser's search provider."""
    from urllib.parse import quote_plus

    providers = {
        "chrome": "https://www.google.com/search?q=",
        "yandex": "https://yandex.com/search/?text=",
        "duckduckgo": "https://duckduckgo.com/?q=",
    }
    key = browser.casefold().strip()
    if key not in providers:
        key = "chrome"
    return providers[key] + quote_plus(query)


def search_web(browser: str, query: str) -> str:
    """Search the web using a fixed HTTPS search endpoint."""
    from urllib.parse import quote_plus

    value = query.strip()
    if not value:
        return "Укажите, что нужно найти."
    if len(value) > 1_000 or any(ord(char) < 32 for char in value):
        return "Поисковый запрос слишком длинный или содержит недопустимые символы."
    return open_destination(browser, value)


def _find_browser_window(browser: str) -> int | None:
    """Find a visible top-level window belonging to the selected browser process."""
    if platform.system() != "Windows":
        return None
    import ctypes
    from ctypes import wintypes

    expected = _EXECUTABLES[browser].casefold()
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    found: list[int] = []
    enum_callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    def visit(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        process = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not process:
            return True
        try:
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(
                process, 0, buffer, ctypes.byref(size)
            ):
                if Path(buffer.value).name.casefold() == expected:
                    found.append(int(hwnd))
                    return False
        finally:
            kernel32.CloseHandle(process)
        return True

    callback = enum_callback_type(visit)
    user32.EnumWindows(callback, 0)
    return found[0] if found else None


def _send_hotkey(expected_hwnd: int, *keys: int) -> None:
    """Send a short virtual-key chord to the foreground window."""
    import ctypes

    user32 = ctypes.windll.user32
    if user32.GetForegroundWindow() != expected_hwnd or not user32.IsWindow(expected_hwnd):
        raise OSError("Фокус окна браузера изменился.")
    for key in keys:
        user32.keybd_event(key, 0, 0, 0)
    for key in reversed(keys):
        user32.keybd_event(key, 0, 0x0002, 0)


def _send_text(value: str, expected_hwnd: int) -> None:
    """Type Unicode text into the focused control using paired SendInput events."""
    import ctypes
    from ctypes import wintypes

    class KeyboardInput(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class InputUnion(ctypes.Union):
        _fields_ = [("ki", KeyboardInput)]

    class Input(ctypes.Structure):
        _anonymous_ = ("union",)
        _fields_ = [("type", wintypes.DWORD), ("union", InputUnion)]

    user32 = ctypes.windll.user32
    encoded = value.encode("utf-16-le")
    for offset in range(0, len(encoded), 2):
        code_unit = int.from_bytes(encoded[offset:offset + 2], "little")
        down = Input(type=1, ki=KeyboardInput(0, code_unit, 0x0004, 0, 0))
        up = Input(type=1, ki=KeyboardInput(0, code_unit, 0x0004 | 0x0002, 0, 0))
        events = (Input * 2)(down, up)
        if user32.GetForegroundWindow() != expected_hwnd or not user32.IsWindow(expected_hwnd):
            raise OSError("Фокус окна браузера изменился; ввод остановлен.")
        if user32.SendInput(2, events, ctypes.sizeof(Input)) != 2:
            raise OSError("Windows не приняла все события ввода текста.")


def control_browser(browser: str, action: str, text: str | None = None) -> str:
    """Control the selected browser window; text actions never press Enter."""
    key = browser.casefold().strip()
    if key not in BROWSER_NAMES:
        return f"Браузер «{browser}» пока не поддерживается."
    if platform.system() != "Windows":
        return "Управление окном браузера доступно только в Windows 11."

    shortcuts = {
        "back": (0x12, 0x25),             # Alt+Left
        "forward": (0x12, 0x27),          # Alt+Right
        "reload": (0x11, 0x52),           # Ctrl+R
        "new_tab": (0x11, 0x54),          # Ctrl+T
        "close_tab": (0x11, 0x57),        # Ctrl+W
        "next_tab": (0x11, 0x09),         # Ctrl+Tab
        "previous_tab": (0x11, 0x10, 0x09),  # Ctrl+Shift+Tab
        "find": (0x11, 0x46),             # Ctrl+F
        "scroll_down": (0x22,),           # PageDown
        "scroll_up": (0x21,),             # PageUp
        "top": (0x11, 0x24),              # Ctrl+Home
        "bottom": (0x11, 0x23),           # Ctrl+End
    }
    text_actions = {"find_text", "type_text"}
    if action not in shortcuts and action not in text_actions:
        return "Это действие управления браузером не поддерживается."
    if action in text_actions:
        if not isinstance(text, str) or not text.strip():
            return "Укажите текст для ввода."
        if len(text) > 500 or any(ord(char) < 32 for char in text):
            return "Текст пустой, слишком длинный или содержит управляющие символы."
    hwnd = _find_browser_window(key)
    if hwnd is None:
        return f"Окно {BROWSER_NAMES[key]} не найдено. Сначала откройте браузер."
    import ctypes

    user32 = ctypes.windll.user32
    if not user32.SetForegroundWindow(hwnd):
        return "Windows не разрешила переключиться на окно браузера. Активируйте его вручную."
    if user32.GetForegroundWindow() != hwnd:
        return "Не удалось активировать окно выбранного браузера."
    try:
        if action == "find_text":
            _send_hotkey(hwnd, *shortcuts["find"])
            _send_text(text, hwnd)
            return "Ищу указанный текст на текущей странице."
        if action == "type_text":
            _send_text(text, hwnd)
            return "Ввёл текст в активное поле. Ничего не отправлял."
        _send_hotkey(hwnd, *shortcuts[action])
    except OSError:
        return "Windows не смогла безопасно передать команду браузеру."
    labels = {
        "back": "Возвращаюсь на предыдущую страницу.",
        "forward": "Перехожу на следующую страницу.",
        "reload": "Обновляю страницу.",
        "new_tab": "Открываю новую вкладку.",
        "close_tab": "Закрываю текущую вкладку.",
        "next_tab": "Переключаюсь на следующую вкладку.",
        "previous_tab": "Переключаюсь на предыдущую вкладку.",
        "find": "Открываю поиск по текущей странице.",
        "scroll_down": "Прокручиваю страницу вниз.",
        "scroll_up": "Прокручиваю страницу вверх.",
        "top": "Перехожу в начало страницы.",
        "bottom": "Перехожу в конец страницы.",
    }
    return labels[action]
