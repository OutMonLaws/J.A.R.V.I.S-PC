"""Installable J.A.R.V.I.S plugin packages (.jarvisplugin).

Plugin handlers execute in a short-lived child process. This contains crashes and
keeps plugin imports out of the GUI process, but it is NOT a security sandbox:
the child still runs as the current Windows user.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any

MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 3 * 1024 * 1024
MAX_COMMAND_CHARS = 4096
MAX_RESULT_CHARS = 16384
PLUGIN_TIMEOUT_SECONDS = 3
PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")

RESERVED_COMMANDS = {
    "помощь", "что ты умеешь", "help", "время", "сколько времени", "который час",
    "дата", "какое сегодня число", "сегодняшняя дата", "состояние системы",
    "статус системы", "информация о системе", "открой блокнот", "запусти блокнот",
    "открой калькулятор", "запусти калькулятор", "открой проводник",
    "запусти проводник", "открой загрузки", "открой папку загрузки",
    "открой браузер", "запусти браузер", "открой настройки",
    "открой параметры windows", "проверь почту", "проверь мою почту",
    "прочитай почту", "последние письма", "что в почте", "есть ли новые письма",
    "какие у меня сегодня события", "что у меня сегодня", "расписание",
    "события календаря", "ближайшие события", "что в календаре", "мои репозитории",
    "покажи репозитории", "репозитории github", "мои проекты на github",
    "отправить письмо", "напиши письмо", "новое письмо", "создать событие",
    "добавить событие", "запланировать событие",
}


class PluginError(ValueError):
    """Raised when a plugin package is invalid or cannot be executed."""



def _kill_process_tree(process: subprocess.Popen[bytes]) -> None:
    """Terminate a plugin runner and its descendants where the OS supports it."""
    # The runner may have exited while descendants remain in its process group.
    try:
        if os.name == "nt":
            system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
            taskkill = system_root / "System32" / "taskkill.exe"
            if taskkill.is_file():
                subprocess.run(
                    [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=False,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        try:
            process.kill()
        except OSError:
            pass
    if process.poll() is None:
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            process.wait()


def _normalize_command(command: str) -> str:
    return " ".join(command.casefold().replace("ё", "е").strip().split())


class PluginManager:
    """Validate plugin packages and execute each handler in a child process.

    Child processes are not sandboxed and retain the current user's OS access.
    """

    def __init__(self, plugin_dir: Path | None = None) -> None:
        if plugin_dir is None:
            base = Path.home() / "AppData" / "Roaming" / "JARVIS" / "plugins"
            if sys.platform != "win32":
                base = Path.home() / ".jarvis" / "plugins"
            plugin_dir = base
        self.plugin_dir = Path(plugin_dir)
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        self._loaded: dict[str, dict[str, Any]] = {}
        self.load_installed()

    def install(self, package: str | Path) -> dict[str, Any]:
        package = Path(package)
        if package.suffix.lower() != ".jarvisplugin":
            raise PluginError("Ожидается файл с расширением .jarvisplugin.")
        try:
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
        if not isinstance(command, str) or len(command) > MAX_COMMAND_CHARS:
            return None
        normalized = _normalize_command(command)
        for plugin_id, manifest in self._loaded.items():
            if normalized not in {_normalize_command(item) for item in manifest["commands"]}:
                continue
            plugin_path = (self.plugin_dir / plugin_id / "plugin.py").resolve()
            runner_path = Path(__file__).with_name("plugin_runner.py").resolve()
            request = json.dumps({"command": command}, ensure_ascii=False) + "\n"
            env = {"SystemRoot": os.environ.get("SystemRoot", r"C:\Windows")}
            if os.environ.get("PATH"):
                env["PATH"] = os.environ["PATH"]
            output_limit = 64 * 1024
            error_limit = 8 * 1024
            stdout_data = bytearray()
            stderr_data = bytearray()
            output_overflow = threading.Event()
            process: subprocess.Popen[bytes] | None = None

            def drain(stream, buffer: bytearray, limit: int) -> None:
                try:
                    while True:
                        chunk = stream.read(8192)
                        if not chunk:
                            break
                        if len(buffer) + len(chunk) <= limit:
                            buffer.extend(chunk)
                        else:
                            output_overflow.set()
                            if process is not None:
                                try:
                                    _kill_process_tree(process)
                                except OSError:
                                    pass
                finally:
                    stream.close()

            try:
                process = subprocess.Popen(
                    [sys.executable, "-I", str(runner_path), str(plugin_path)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    cwd=str(plugin_path.parent), env=env, shell=False, close_fds=True,
                    start_new_session=(os.name != "nt"),
                    creationflags=(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0),
                )
                assert process.stdin is not None
                assert process.stdout is not None
                assert process.stderr is not None
                readers = [
                    threading.Thread(target=drain, args=(process.stdout, stdout_data, output_limit), daemon=True),
                    threading.Thread(target=drain, args=(process.stderr, stderr_data, error_limit), daemon=True),
                ]
                for reader in readers:
                    reader.start()
                process.stdin.write(request.encode("utf-8"))
                process.stdin.close()
                try:
                    process.wait(timeout=PLUGIN_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    _kill_process_tree(process)
                    return f"Плагин «{manifest['name']}» превысил лимит времени выполнения."
                for reader in readers:
                    reader.join(timeout=1)
                # A plugin may spawn a background child and return normally.
                # Clean up the process group even after the runner has exited.
                _kill_process_tree(process)
            except OSError as exc:
                if process is not None and process.poll() is None:
                    _kill_process_tree(process)
                return f"Не удалось запустить плагин «{manifest['name']}»: {exc}"
            if output_overflow.is_set():
                return f"Плагин «{manifest['name']}» превысил лимит вывода."
            stdout_text = stdout_data.decode("utf-8", errors="replace")
            stderr_text = stderr_data.decode("utf-8", errors="replace")
            try:
                payload = json.loads(stdout_text.strip().splitlines()[-1])
            except (json.JSONDecodeError, IndexError):
                detail = stderr_text[-1000:].strip()
                return f"Ошибка плагина «{manifest['name']}»: {detail or 'нет корректного ответа'}"
            if not isinstance(payload, dict):
                return f"Плагин «{manifest['name']}» вернул некорректный формат ответа."
            if process.returncode != 0 or "error" in payload:
                return f"Ошибка плагина «{manifest['name']}»: {payload.get('error', 'сбой процесса')}"
            result = payload.get("result")
            if not isinstance(result, str):
                return f"Плагин «{manifest['name']}» вернул ответ неверного типа."
            if len(result) > MAX_RESULT_CHARS:
                return f"Плагин «{manifest['name']}» вернул слишком длинный ответ."
            return result
        return None

    def remove(self, plugin_id: str) -> None:
        if plugin_id not in self._loaded:
            raise PluginError("Плагин не найден или не загружен.")
        shutil.rmtree(self.plugin_dir / plugin_id)
        del self._loaded[plugin_id]
