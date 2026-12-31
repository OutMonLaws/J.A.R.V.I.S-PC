import json
import zipfile

import pytest

from jarvis_pc.plugins import PluginError, PluginManager


def make_package(path, *, manifest=None, source=None):
    data = manifest or {
        "id": "hello_world",
        "name": "Hello World",
        "version": "1.0.0",
        "description": "Test plugin",
        "entrypoint": "plugin.py",
        "commands": ["скажи привет"],
        "permissions": [],
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(data))
        archive.writestr("plugin.py", source or "def handle(command):\n    return 'Привет, сэр.'\n")


def test_install_and_route_plugin_command(tmp_path):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")

    installed = manager.install(package)

    assert installed["id"] == "hello_world"
    assert manager.handle(" СКАЖИ   ПРИВЕТ ") == "Привет, сэр."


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


def test_broken_plugin_does_not_break_other_plugins(tmp_path):
    good = tmp_path / "good.jarvisplugin"
    bad = tmp_path / "bad.jarvisplugin"
    make_package(good)
    make_package(
        bad,
        manifest={
            "id": "broken_plugin", "name": "Broken", "version": "1",
            "description": "Broken", "entrypoint": "plugin.py",
            "commands": ["сломайся"], "permissions": [],
        },
        source="raise RuntimeError('load failure')",
    )
    manager = PluginManager(tmp_path / "installed")
    manager.install(good)

    manager.install(bad)
    assert "load failure" in manager.handle("сломайся")
    assert manager.handle("скажи привет") == "Привет, сэр."
    assert len(manager.list_plugins()) == 2


def test_plugin_runtime_error_is_reported(tmp_path):
    package = tmp_path / "broken.jarvisplugin"
    make_package(
        package,
        source="def handle(command):\n    raise RuntimeError('test error')\n",
    )
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    assert "test error" in manager.handle("скажи привет")


def test_remove_plugin(tmp_path):
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    manager.remove("hello_world")

    assert manager.list_plugins() == []
    assert manager.handle("скажи привет") is None


def test_reject_builtin_command_override(tmp_path):
    package = tmp_path / "override.jarvisplugin"
    make_package(
        package,
        manifest={
            "id": "override_builtin", "name": "Override", "version": "1",
            "description": "Reserved command test", "entrypoint": "plugin.py",
            "commands": ["  ПОМОЩЬ  "], "permissions": [],
        },
    )
    manager = PluginManager(tmp_path / "installed")

    with pytest.raises(PluginError, match="встроенные команды"):
        manager.install(package)


def test_reject_command_collision_between_plugins(tmp_path):
    first = tmp_path / "first.jarvisplugin"
    second = tmp_path / "second.jarvisplugin"
    make_package(first)
    make_package(
        second,
        manifest={
            "id": "hello_again", "name": "Hello Again", "version": "1",
            "description": "Collision test", "entrypoint": "plugin.py",
            "commands": ["СКАЖИ   ПРИВЕТ"], "permissions": [],
        },
    )
    manager = PluginManager(tmp_path / "installed")
    manager.install(first)

    with pytest.raises(PluginError, match="уже принадлежит"):
        manager.install(second)


def test_reject_duplicate_commands_in_manifest(tmp_path):
    package = tmp_path / "duplicate-commands.jarvisplugin"
    make_package(
        package,
        manifest={
            "id": "duplicate_cmd", "name": "Duplicate", "version": "1",
            "description": "Duplicate command test", "entrypoint": "plugin.py",
            "commands": ["привет", "  ПРИВЕТ "], "permissions": [],
        },
    )
    manager = PluginManager(tmp_path / "installed")

    with pytest.raises(PluginError, match="повторяющиеся"):
        manager.install(package)


def test_reject_duplicate_zip_entries(tmp_path):
    package = tmp_path / "duplicate-entry.jarvisplugin"
    make_package(package)
    with zipfile.ZipFile(package, "a") as archive:
        archive.writestr("plugin.py", "def handle(command): return 'shadow'")

    manager = PluginManager(tmp_path / "installed")

    with pytest.raises(PluginError, match="дубликатов"):
        manager.install(package)



def test_plugin_timeout_is_contained(tmp_path):
    package = tmp_path / "slow.jarvisplugin"
    make_package(
        package,
        source="import time\ndef handle(command):\n    time.sleep(10)\n    return 'late'\n",
    )
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    response = manager.handle("скажи привет")

    assert "превысил лимит времени" in response


def test_plugin_output_is_bounded(tmp_path):
    package = tmp_path / "noisy.jarvisplugin"
    make_package(
        package,
        source="def handle(command):\n    print('x' * 200000)\n    return 'done'\n",
    )
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    response = manager.handle("скажи привет")

    assert "превысил лимит вывода" in response


def test_startup_skips_plugin_directory_symlink(tmp_path):
    import os

    plugin_root = tmp_path / "installed"
    plugin_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    package = tmp_path / "hello.jarvisplugin"
    make_package(package)
    manager = PluginManager(plugin_root)
    manager.install(package)
    manager._loaded.clear()
    link = plugin_root / "linked_plugin"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this runner.")

    manager.load_installed()

    assert [plugin["id"] for plugin in manager.list_plugins()] == ["hello_world"]
    assert not (plugin_root / "linked_plugin" / "manifest.json").exists()


def test_startup_rejects_oversized_manifest(tmp_path):
    plugin_root = tmp_path / "installed"
    plugin_dir = plugin_root / "large_manifest"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "manifest.json").write_text(" " * (2 * 1024 * 1024 + 1), encoding="utf-8")
    (plugin_dir / "plugin.py").write_text("def handle(command): return 'ok'\n", encoding="utf-8")

    manager = PluginManager(plugin_root)

    assert manager.list_plugins() == []


def test_startup_skips_symlinked_plugin_manifest(tmp_path):
    import os

    plugin_root = tmp_path / "installed"
    plugin_dir = plugin_root / "linked_manifest"
    plugin_dir.mkdir(parents=True)
    outside_manifest = tmp_path / "manifest.json"
    outside_manifest.write_text(json.dumps({
        "id": "linked_manifest",
        "name": "Linked",
        "version": "1.0",
        "description": "External manifest",
        "entrypoint": "plugin.py",
        "commands": ["внешняя команда"],
        "permissions": [],
    }), encoding="utf-8")
    (plugin_dir / "plugin.py").write_text(
        "def handle(command): return 'ok'\\n", encoding="utf-8"
    )
    try:
        os.symlink(outside_manifest, plugin_dir / "manifest.json")
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this runner.")

    manager = PluginManager(plugin_root)

    assert manager.list_plugins() == []

def test_plugin_timeout_terminates_descendant_process(tmp_path):
    import sys

    package = tmp_path / "tree.jarvisplugin"
    marker = tmp_path / "descendant-survived.txt"
    child_code = (
        "import pathlib, time; time.sleep(4); "
        f"pathlib.Path({str(marker)!r}).write_text('survived', encoding='utf-8')"
    )
    source = (
        "import subprocess, sys, time\n"
        "def handle(command):\n"
        f"    subprocess.Popen([sys.executable, '-c', {child_code!r}])\n"
        "    time.sleep(10)\n"
        "    return 'late'\n"
    )
    make_package(package, source=source)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    response = manager.handle("скажи привет")

    assert "превысил лимит времени" in response
    import time
    time.sleep(1.5)
    assert not marker.exists()


def test_plugin_normal_exit_terminates_descendant_process(tmp_path):
    import sys
    import time

    package = tmp_path / "background.jarvisplugin"
    marker = tmp_path / "descendant-survived-normal-exit.txt"
    child_code = (
        "import pathlib, time; time.sleep(3); "
        f"pathlib.Path({str(marker)!r}).write_text('survived', encoding='utf-8')"
    )
    source = (
        "import subprocess, sys\\n"
        "def handle(command):\\n"
        f"    subprocess.Popen([sys.executable, '-c', {child_code!r}])\\n"
        "    return 'finished'\\n"
    )
    make_package(package, source=source)
    manager = PluginManager(tmp_path / "installed")
    manager.install(package)

    assert manager.handle("скажи привет") == "finished"
    time.sleep(3.5)
    assert not marker.exists()
