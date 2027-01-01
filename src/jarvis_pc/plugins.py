"""Installable J.A.R.V.I.S plugin packages (.jarvisplugin).

Plugin code is executed only through the Windows AppContainer backend.
There is no fallback to an ordinary same-user process.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
import threading
import zipfile
from pathlib import Path
from typing import Any

from .appcontainer import AppContainerError, run_plugin
from .appcontainer_profiles import (
    AppContainerProfileError,
    cleanup_stale_plugin_acl,
    delete_plugin_profile,
)

MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 3 * 1024 * 1024
MAX_COMMAND_CHARS = 4096
MAX_RESULT_CHARS = 16384
PLUGIN_TIMEOUT_SECONDS = 3
MAX_INSTALL_ATTEMPTS_PER_MINUTE = 5
MAX_PACKAGE_FILE_BYTES = 4 * 1024 * 1024
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")

RESERVED_COMMANDS = {
    "помощь", "что ты умеешь", "help", "время", "сколько времени", "который час",
    "дата", "какое сегодня число", "сегодняшняя дата", "состояние системы",
    "статус системы", "информация о системе", "открой блокнот", "запусти блокнот",
    "открой калькулятор", "запусти калькулятор", "открой проводник",
    "запусти проводник", "открой загрузки", "открой папку загрузки",
    "открой браузер", "запусти браузер", "открой chrome", "запусти chrome", "открой яндекс", "запусти яндекс", "открой duckduckgo", "запусти duckduckgo", "открой настройки",
    "открой параметры windows", "назад", "вперед", "вперёд", "обнови страницу", "перезагрузи страницу", "новая вкладка", "закрой вкладку", "следующая вкладка", "предыдущая вкладка", "прокрути вниз", "прокрути вверх", "в начало страницы", "в конец страницы", "проверь почту", "проверь мою почту",
    "прочитай почту", "последние письма", "что в почте", "есть ли новые письма",
    "какие у меня сегодня события", "что у меня сегодня", "расписание",
    "события календаря", "ближайшие события", "что в календаре", "мои репозитории",
    "покажи репозитории", "репозитории github", "мои проекты на github",
    "отправить письмо", "напиши письмо", "новое письмо", "создать событие",
    "добавить событие", "запланировать событие",
}


class PluginError(ValueError):
    """Raised when a plugin package is invalid or cannot be executed."""



def _normalize_command(command: str) -> str:
    return " ".join(command.casefold().replace("ё", "е").strip().split())


class PluginManager:
    """Validate packages and route handlers exclusively through Windows AppContainer."""

    def __init__(self, plugin_dir: Path | None = None) -> None:
        if plugin_dir is None:
            base = Path.home() / "AppData" / "Roaming" / "JARVIS" / "plugins"
            if sys.platform != "win32":
                base = Path.home() / ".jarvis" / "plugins"
            plugin_dir = base
        self.plugin_dir = Path(plugin_dir)
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        self._loaded: dict[str, dict[str, Any]] = {}
        self._install_lock = threading.Lock()
        self._install_attempts: list[float] = []
        self.load_installed()

    def install(self, package: str | Path) -> dict[str, Any]:
        package = Path(package)
        now = time.monotonic()
        with self._install_lock:
            self._install_attempts = [
                attempt for attempt in self._install_attempts if now - attempt < 60.0
            ]
            if len(self._install_attempts) >= MAX_INSTALL_ATTEMPTS_PER_MINUTE:
                raise PluginError(
                    "Слишком много попыток установки плагинов. Подождите минуту."
                )
            # Count failed attempts too, so malformed packages cannot be used
            # to force unbounded ZIP parsing and filesystem work.
            self._install_attempts.append(now)
        if package.suffix.lower() != ".jarvisplugin":
            raise PluginError("Ожидается файл с расширением .jarvisplugin.")
        try:
            if package.stat().st_size > MAX_PACKAGE_FILE_BYTES:
                raise PluginError("Размер архива плагина превышает 4 МБ.")
            with zipfile.ZipFile(package) as archive:
                entries = archive.infolist()
                names = [info.filename for info in entries]
                if len(names) != 2 or set(names) != {"manifest.json", "plugin.py"}:
                    raise PluginError(
                        "Пакет должен содержать ровно manifest.json и plugin.py без дубликатов."
                    )
                if any(info.file_size > MAX_PACKAGE_BYTES for info in entries):
                    raise PluginError("Файл плагина превышает допустимый размер 2 МБ.")
                if sum(info.file_size for info in entries) > MAX_ARCHIVE_BYTES:
                    raise PluginError("Распакованный пакет превышает допустимый размер 3 МБ.")
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                source = archive.read("plugin.py")
        except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PluginError(f"Не удалось прочитать пакет плагина: {exc}") from exc

        self._validate_manifest(manifest)
        try:
            compile(source.decode("utf-8"), "plugin.py", "exec")
        except (UnicodeDecodeError, SyntaxError) as exc:
            raise PluginError(f"Исходный код плагина некорректен: {exc}") from exc

        plugin_id = manifest["id"]
        target = self.plugin_dir / plugin_id
        if target.exists():
            raise PluginError(f"Плагин «{plugin_id}» уже установлен.")
        self._validate_command_collisions(manifest)
        target.mkdir(parents=True)
        try:
            (target / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (target / "plugin.py").write_bytes(source)
            self._loaded[plugin_id] = manifest
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            self._loaded.pop(plugin_id, None)
            raise
        return dict(manifest)

    @staticmethod
    def _validate_manifest(manifest: Any) -> None:
        if not isinstance(manifest, dict):
            raise PluginError("manifest.json должен содержать JSON-объект.")
        required = ("id", "name", "version", "description", "entrypoint", "commands", "permissions")
        if any(key not in manifest for key in required):
            raise PluginError("В manifest.json отсутствуют обязательные поля.")
        if not isinstance(manifest["id"], str) or not PLUGIN_ID.fullmatch(manifest["id"]):
            raise PluginError("Некорректный id плагина.")
        limits = {"name": 120, "version": 64, "description": 1000}
        for field, maximum in limits.items():
            value = manifest[field]
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                raise PluginError(f"Поле {field} должно содержать от 1 до {maximum} символов.")
        if manifest["entrypoint"] != "plugin.py":
            raise PluginError("Поддерживается только точка входа plugin.py.")
        commands = manifest["commands"]
        if not isinstance(commands, list) or not commands or len(commands) > 100 or any(
            not isinstance(item, str) or not item.strip() or len(item) > 256 for item in commands
        ):
            raise PluginError("commands должен быть непустым списком команд.")
        normalized = [_normalize_command(item) for item in commands]
        if len(normalized) != len(set(normalized)):
            raise PluginError("Список commands содержит повторяющиеся команды.")
        permissions = manifest["permissions"]
        if not isinstance(permissions, list) or len(permissions) > 32 or any(
            not isinstance(item, str) or len(item) > 64 for item in permissions
        ):
            raise PluginError("permissions должен быть списком строк.")
        if permissions:
            raise PluginError(
                "Плагины пока не поддерживают разрешения: доступ к файлам, сети и аккаунтам "
                "выдаётся только через отдельный брокер возможностей."
            )

    def _validate_command_collisions(self, manifest: dict[str, Any]) -> None:
        commands = {_normalize_command(item) for item in manifest["commands"]}
        reserved = commands & RESERVED_COMMANDS
        if reserved:
            raise PluginError(
                "Плагин не может переопределять встроенные команды: " + ", ".join(sorted(reserved))
            )
        for installed in self._loaded.values():
            overlap = commands & {_normalize_command(item) for item in installed["commands"]}
            if overlap:
                raise PluginError(
                    "Команда уже принадлежит установленному плагину: " + ", ".join(sorted(overlap))
                )

    def load_installed(self) -> None:
        self._loaded.clear()
        for folder in sorted(self.plugin_dir.iterdir()):
            # Never follow plugin-directory symlinks outside the managed directory.
            if folder.is_symlink() or not folder.is_dir():
                continue
            try:
                manifest_path = folder / "manifest.json"
                source_path = folder / "plugin.py"
                # Reject links inside a plugin directory as well as linked directories.
                # Otherwise a seemingly local manifest/source could resolve outside the plugin root.
                if manifest_path.is_symlink() or source_path.is_symlink():
                    raise PluginError("Файлы плагина не могут быть символьными ссылками.")
                if manifest_path.stat().st_size > MAX_PACKAGE_BYTES:
                    raise PluginError("Манифест плагина превышает допустимый размер 2 МБ.")
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                self._validate_manifest(manifest)
                if manifest["id"] != folder.name:
                    raise PluginError("ID плагина не совпадает с именем каталога.")
                # A previous process may have crashed after granting temporary
                # ACLs. Revoke this SID's exact grants before making the plugin
                # available to the command router.
                cleanup_stale_plugin_acl(folder.name, folder)
                self._validate_command_collisions(manifest)
                if source_path.stat().st_size > MAX_PACKAGE_BYTES:
                    raise PluginError("Файл плагина превышает допустимый размер 2 МБ.")
                source = source_path.read_bytes()
                if len(source) > MAX_PACKAGE_BYTES:
                    raise PluginError("Файл плагина превышает допустимый размер 2 МБ.")
                compile(source.decode("utf-8"), "plugin.py", "exec")
                self._loaded[folder.name] = manifest
            except Exception:
                # A broken or conflicting plugin is disabled without executing it.
                continue

    def list_plugins(self) -> list[dict[str, Any]]:
        return [dict(manifest) for manifest in self._loaded.values()]

    def handle(self, command: str) -> str | None:
        """Run a matching plugin only through the fail-closed AppContainer backend."""
        if not isinstance(command, str) or len(command) > MAX_COMMAND_CHARS:
            return None
        normalized = _normalize_command(command)
        for plugin_id, manifest in self._loaded.items():
            if normalized not in {_normalize_command(item) for item in manifest["commands"]}:
                continue
            try:
                result = run_plugin(
                    plugin_id, self.plugin_dir / plugin_id, command,
                    timeout_seconds=PLUGIN_TIMEOUT_SECONDS,
                )
                return result[:MAX_RESULT_CHARS]
            except AppContainerError as exc:
                return f"Плагин «{manifest['name']}» заблокирован песочницей: {exc}"
            except Exception:
                # Any unexpected launcher failure must never fall back to an
                # ordinary process running with the user's Windows token.
                return f"Плагин «{manifest['name']}» не запущен: ошибка защитного механизма."
        return None

    def remove(self, plugin_id: str) -> None:
        if plugin_id not in self._loaded:
            raise PluginError("Плагин не найден или не загружен.")
        try:
            # Delete the Windows profile before removing package files. If the
            # profile is still in use, preserve the plugin so cleanup can retry.
            delete_plugin_profile(plugin_id)
        except AppContainerProfileError as exc:
            raise PluginError(str(exc)) from exc
        shutil.rmtree(self.plugin_dir / plugin_id)
        del self._loaded[plugin_id]
