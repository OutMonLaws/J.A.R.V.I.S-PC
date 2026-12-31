"""Installable J.A.R.V.I.S plugin packages (.jarvisplugin)."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

MAX_PACKAGE_BYTES = 2 * 1024 * 1024
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")


class PluginError(ValueError):
    """Raised when a plugin package is invalid or cannot be loaded."""


class PluginManager:
    """Loads user-installed Python plugins from validated .jarvisplugin archives.

    Plugins are trusted executable code, not sandboxed. The UI must obtain
    explicit user consent before installation.
    """

    def __init__(self, plugin_dir: Path | None = None) -> None:
        if plugin_dir is None:
            base = Path.home() / "AppData" / "Roaming" / "JARVIS" / "plugins"
            if sys.platform != "win32":
                base = Path.home() / ".jarvis" / "plugins"
            plugin_dir = base
        self.plugin_dir = Path(plugin_dir)
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        self._loaded: dict[str, tuple[dict[str, Any], ModuleType]] = {}
        self.load_installed()

    def install(self, package: str | Path) -> dict[str, Any]:
        package = Path(package)
        if package.suffix.lower() != ".jarvisplugin":
            raise PluginError("Ожидается файл с расширением .jarvisplugin.")
        try:
            with zipfile.ZipFile(package) as archive:
                names = set(archive.namelist())
                if names != {"manifest.json", "plugin.py"}:
                    raise PluginError(
                        "Пакет должен содержать только manifest.json и plugin.py."
                    )
                if any(info.file_size > MAX_PACKAGE_BYTES for info in archive.infolist()):
                    raise PluginError("Файл плагина превышает допустимый размер 2 МБ.")
                manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
                source = archive.read("plugin.py")
        except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PluginError(f"Не удалось прочитать пакет плагина: {exc}") from exc

        self._validate_manifest(manifest)
        plugin_id = manifest["id"]
        target = self.plugin_dir / plugin_id
        if target.exists():
            raise PluginError(f"Плагин «{plugin_id}» уже установлен.")
        target.mkdir(parents=True)
        try:
            (target / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (target / "plugin.py").write_bytes(source)
            self._load_one(target, manifest)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            self._loaded.pop(plugin_id, None)
            raise
        return manifest

    @staticmethod
    def _validate_manifest(manifest: Any) -> None:
        if not isinstance(manifest, dict):
            raise PluginError("manifest.json должен содержать JSON-объект.")
        required = ("id", "name", "version", "description", "entrypoint", "commands", "permissions")
        if any(key not in manifest for key in required):
            raise PluginError("В manifest.json отсутствуют обязательные поля.")
        if not isinstance(manifest["id"], str) or not PLUGIN_ID.fullmatch(manifest["id"]):
            raise PluginError("Некорректный id плагина.")
        for field in ("name", "version", "description"):
            if not isinstance(manifest[field], str) or not manifest[field].strip():
                raise PluginError(f"Поле {field} должно быть непустой строкой.")
        if manifest["entrypoint"] != "plugin.py":
            raise PluginError("Поддерживается только точка входа plugin.py.")
        commands = manifest["commands"]
        if not isinstance(commands, list) or not commands or any(
            not isinstance(item, str) or not item.strip() for item in commands
        ):
            raise PluginError("commands должен быть непустым списком команд.")
        if not isinstance(manifest["permissions"], list) or any(
            not isinstance(item, str) for item in manifest["permissions"]
        ):
            raise PluginError("permissions должен быть списком строк.")

    def _load_one(self, folder: Path, manifest: dict[str, Any]) -> None:
        plugin_id = manifest["id"]
        path = folder / "plugin.py"
        spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{plugin_id}", path)
        if spec is None or spec.loader is None:
            raise PluginError(f"Не удалось загрузить плагин «{plugin_id}».")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not callable(getattr(module, "handle", None)):
            raise PluginError("В plugin.py должна быть функция handle(command).")
        self._loaded[plugin_id] = (manifest, module)

    def load_installed(self) -> None:
        for folder in sorted(self.plugin_dir.iterdir()):
            if not folder.is_dir():
                continue
            try:
                manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
                self._validate_manifest(manifest)
                if manifest["id"] != folder.name:
                    raise PluginError("ID плагина не совпадает с именем каталога.")
                self._load_one(folder, manifest)
            except Exception:
                # A broken third-party plugin must not prevent J.A.R.V.I.S startup.
                self._loaded.pop(folder.name, None)

    def list_plugins(self) -> list[dict[str, Any]]:
        return [dict(manifest) for manifest, _ in self._loaded.values()]

    def handle(self, command: str) -> str | None:
        normalized = " ".join(command.casefold().strip().split())
        for manifest, module in self._loaded.values():
            commands = {" ".join(item.casefold().strip().split()) for item in manifest["commands"]}
            if normalized not in commands:
                continue
            try:
                result = module.handle(command)
            except Exception as exc:
                return f"Ошибка плагина «{manifest['name']}»: {exc}"
            if result is None:
                return f"Плагин «{manifest['name']}» не вернул ответ."
            if not isinstance(result, str):
                return f"Плагин «{manifest['name']}» вернул ответ неверного типа."
            return result
        return None

    def remove(self, plugin_id: str) -> None:
        if plugin_id not in self._loaded:
            raise PluginError("Плагин не найден или не загружен.")
        shutil.rmtree(self.plugin_dir / plugin_id)
        del self._loaded[plugin_id]
