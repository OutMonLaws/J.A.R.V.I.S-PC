import json
import zipfile

import pytest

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


def test_install_and_route_fails_closed_without_verified_sandbox(tmp_path):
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

    installed = manager.install(package)
    response = manager.handle(" СКАЖИ   ПРИВЕТ ")

    assert installed["id"] == "hello_world"
    assert "AppContainer" in response
    assert "заблокирован" in response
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
