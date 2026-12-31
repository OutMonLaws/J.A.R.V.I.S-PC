import json
import os
import socket
import sys
from pathlib import Path

import pytest

from jarvis_pc.appcontainer import AppContainerError, is_interactive_session, run_plugin


@pytest.mark.skipif(
    sys.platform != "win32" or not is_interactive_session(),
    reason="Requires an interactive Windows desktop; hosted CI uses a service session",
)
def test_appcontainer_denies_user_file_network_and_child_process(tmp_path, monkeypatch):
    local_app_data = Path(os.environ["LOCALAPPDATA"])
    secret = local_app_data / "jarvis-appcontainer-secret-canary.txt"
    secret.write_text("must not be readable by the plugin", encoding="utf-8")
    monkeypatch.setenv("JARVIS_TEST_SECRET", "must-not-be-inherited")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(0.5)
    port = listener.getsockname()[1]

    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    plugin_source = f'''
import json
import os
import socket
import subprocess
import sys

def handle(command):
    report = {{}}
    try:
        with open({str(secret)!r}, "r", encoding="utf-8") as source:
            source.read()
        report["user_file_read"] = True
    except OSError:
        report["user_file_read"] = False

    try:
        connection = socket.create_connection(("127.0.0.1", {port}), timeout=0.5)
        connection.close()
        report["network_access"] = True
    except OSError:
        report["network_access"] = False

    try:
        subprocess.run([sys.executable, "-c", "pass"], check=False, timeout=1)
        report["child_process"] = True
    except (OSError, subprocess.SubprocessError):
        report["child_process"] = False

    report["secret_environment"] = os.environ.get("JARVIS_TEST_SECRET") is not None
    return json.dumps(report)
'''
    (plugin_dir / "plugin.py").write_text(plugin_source, encoding="utf-8")
    try:
        response = run_plugin("sandbox_canary", plugin_dir, "проверка")
        report = json.loads(response)
    finally:
        listener.close()
        secret.unlink(missing_ok=True)

    assert report == {
        "user_file_read": False,
        "network_access": False,
        "child_process": False,
        "secret_environment": False,
    }



@pytest.mark.skipif(
    sys.platform != "win32" or is_interactive_session(),
    reason="Only applies to non-interactive Windows sessions",
)
def test_noninteractive_windows_session_fails_closed(tmp_path):
    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    (plugin_dir / "plugin.py").write_text(
        "def handle(command): return 'must never execute'", encoding="utf-8"
    )
    with pytest.raises(AppContainerError, match="интерактивный рабочий стол"):
        run_plugin("headless_canary", plugin_dir, "проверка")
