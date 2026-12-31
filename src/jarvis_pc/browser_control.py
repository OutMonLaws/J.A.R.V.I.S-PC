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
