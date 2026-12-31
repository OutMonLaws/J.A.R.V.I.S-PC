import json
import zipfile

import pytest

from jarvis_pc.appcontainer import AppContainerError
from jarvis_pc.plugins import PluginError, PluginManager


def make_package(path, *, manifest=None, source=None):
    data = manifest or {
        "id": "hello_world", "name": "Hello World", "version": "1.0.0",
        "description": "Test plugin", "entrypoint": "plugin.py",
        "commands": ["скажи привет"], "permissions": [],
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(data))
        archive.writestr("plugin.py", source or "def handle(command): return 'Привет.'")


def test_matching_command_uses_appcontainer_backend(tmp_path, monkeypatch):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)
    calls = []

    def fake_run(plugin_id, plugin_dir, command, *, timeout_seconds):
        calls.append((plugin_id, plugin_dir, command, timeout_seconds))
        return "Изолированный ответ"

    monkeypatch.setattr("jarvis_pc.plugins.run_plugin", fake_run)
    assert manager.handle(" СКАЖИ   ПРИВЕТ ") == "Изолированный ответ"
    assert calls[0][0] == "hello_world"
    assert calls[0][2] == " СКАЖИ   ПРИВЕТ "


def test_sandbox_failure_never_falls_back_to_normal_process(tmp_path, monkeypatch):
    package = tmp_path / "hello.jarvisplugin"
    marker = tmp_path / "plugin-executed.txt"
    source = (
        "from pathlib import Path\n"
        "def handle(command):\n"
        f"    Path({str(marker)!r}).write_text('executed')\n"
        "    return 'unsafe'\n"
    )
    make_package(package, source=source)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    def fail_closed(*args, **kwargs):
        raise AppContainerError("AppContainer недоступен")

    monkeypatch.setattr("jarvis_pc.plugins.run_plugin", fail_closed)
    response = manager.handle("скажи привет")

    assert "AppContainer" in response
    assert not marker.exists()


def test_reject_duplicate_plugin(tmp_path):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)
    with pytest.raises(PluginError, match="уже установлен"):
        manager.install(package)


def test_reject_package_with_unexpected_files(tmp_path):
    package = tmp_path / "unsafe.jarvisplugin"
    make_package(package)
    with zipfile.ZipFile(package, "a") as archive:
        archive.writestr("../outside.py", "raise RuntimeError()")
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="ровно manifest"):
        manager.install(package)


def test_reject_builtin_command_override(tmp_path):
    package = tmp_path / "override.jarvisplugin"
    make_package(package, manifest={
        "id": "override_builtin", "name": "Override", "version": "1",
        "description": "Reserved command test", "entrypoint": "plugin.py",
        "commands": ["  ПОМОЩЬ  "], "permissions": [],
    })
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="встроенные команды"):
        manager.install(package)


def test_reject_duplicate_zip_entries(tmp_path):
    package = tmp_path / "duplicate-entry.jarvisplugin"
    make_package(package)
    with zipfile.ZipFile(package, "a") as archive:
        archive.writestr("plugin.py", "def handle(command): return 'shadow'")
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="дубликатов"):
        manager.install(package)


def test_reject_duplicate_commands_in_manifest(tmp_path):
    package = tmp_path / "duplicate-commands.jarvisplugin"
    make_package(package, manifest={
        "id": "duplicate_cmd", "name": "Duplicate", "version": "1",
        "description": "Duplicate command test", "entrypoint": "plugin.py",
        "commands": ["привет", "  ПРИВЕТ "], "permissions": [],
    })
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="повторяющиеся"):
        manager.install(package)


def test_reject_requested_permissions_until_broker_exists(tmp_path):
    package = tmp_path / "permissions.jarvisplugin"
    make_package(package, manifest={
        "id": "needs_net", "name": "Needs network", "version": "1",
        "description": "Permission test", "entrypoint": "plugin.py",
        "commands": ["проверь сервер"], "permissions": ["network"],
    })
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="не поддерживают разрешения"):
        manager.install(package)


def test_unknown_command_returns_none(tmp_path):
    manager = PluginManager(tmp_path / "installed")
    assert manager.handle("неизвестная команда") is None


def test_remove_plugin(tmp_path):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)
    manager.remove("hello_world")
    assert manager.list_plugins() == []
    assert manager.handle("скажи привет") is None



def test_plugin_installation_is_rate_limited(tmp_path):
    manager = PluginManager(tmp_path / "installed")
    missing = tmp_path / "missing.jarvisplugin"
    for _ in range(5):
        with pytest.raises(PluginError, match="Не удалось прочитать пакет"):
            manager.install(missing)
    with pytest.raises(PluginError, match="Слишком много попыток"):
        manager.install(missing)


def test_plugin_archive_file_size_is_bounded(tmp_path):
    package = tmp_path / "oversized.jarvisplugin"
    package.write_bytes(b"x" * (4 * 1024 * 1024 + 1))
    manager = PluginManager(tmp_path / "installed")
    with pytest.raises(PluginError, match="превышает 4 МБ"):
        manager.install(package)



def test_remove_plugin_preserves_files_when_profile_cleanup_fails(tmp_path, monkeypatch):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)
    plugin_dir = tmp_path / "installed" / "hello_world"

    def fail_cleanup(plugin_id):
        from jarvis_pc.appcontainer_profiles import AppContainerProfileError
        raise AppContainerProfileError("profile is still in use")

    monkeypatch.setattr("jarvis_pc.plugins.delete_plugin_profile", fail_cleanup)
    with pytest.raises(PluginError, match="profile is still in use"):
        manager.remove("hello_world")

    assert plugin_dir.is_dir()
    assert manager.list_plugins()[0]["id"] == "hello_world"


def test_profile_cleanup_rejects_invalid_plugin_id():
    from jarvis_pc.appcontainer_profiles import (
        AppContainerProfileError,
        delete_plugin_profile,
    )

    with pytest.raises(AppContainerProfileError, match="Некорректный ID"):
        delete_plugin_profile("../outside")



def test_startup_revokes_stale_plugin_acl_before_loading(tmp_path, monkeypatch):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    installed = tmp_path / "installed"
    PluginManager(installed).install(package)
    calls = []

    def cleanup(plugin_id, plugin_dir):
        calls.append((plugin_id, plugin_dir))

    monkeypatch.setattr("jarvis_pc.plugins.cleanup_stale_plugin_acl", cleanup)
    manager = PluginManager(installed)

    assert [item["id"] for item in manager.list_plugins()] == ["hello_world"]
    assert calls == [("hello_world", installed / "hello_world")]


def test_startup_disables_plugin_if_stale_acl_cleanup_fails(tmp_path, monkeypatch):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    installed = tmp_path / "installed"
    PluginManager(installed).install(package)

    def fail_cleanup(plugin_id, plugin_dir):
        from jarvis_pc.appcontainer_profiles import AppContainerProfileError
        raise AppContainerProfileError("ACL cleanup failed")

    monkeypatch.setattr("jarvis_pc.plugins.cleanup_stale_plugin_acl", fail_cleanup)
    manager = PluginManager(installed)
    assert manager.list_plugins() == []
