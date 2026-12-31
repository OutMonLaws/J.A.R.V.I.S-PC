import ctypes
import json
import os
import socket
import sys
import uuid
from ctypes import wintypes
from pathlib import Path

import pytest

from jarvis_pc.appcontainer import AppContainerError, is_interactive_session, run_plugin


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


@pytest.mark.skipif(
    sys.platform != "win32" or not is_interactive_session(),
    reason="Requires an interactive Windows desktop; hosted CI uses a service session",
)
def test_appcontainer_denies_user_file_network_credentials_and_child_process(tmp_path, monkeypatch):
    local_app_data = Path(os.environ["LOCALAPPDATA"])
    secret = local_app_data / "jarvis-appcontainer-secret-canary.txt"
    secret.write_text("must not be readable by the plugin", encoding="utf-8")
    monkeypatch.setenv("JARVIS_TEST_SECRET", "must-not-be-inherited")

    advapi = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    advapi.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), wintypes.DWORD]
    advapi.CredWriteW.restype = wintypes.BOOL
    advapi.CredReadW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi.CredReadW.restype = wintypes.BOOL
    advapi.CredFree.argtypes = [ctypes.c_void_p]
    advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    advapi.CredDeleteW.restype = wintypes.BOOL

    credential_target = "JARVIS-SANDBOX-PROBE-" + uuid.uuid4().hex
    credential_blob = ctypes.create_string_buffer(b"temporary-canary")
    credential = CREDENTIALW(
        0, 1, credential_target, None, FILETIME(),
        len(b"temporary-canary"),
        ctypes.cast(credential_blob, ctypes.POINTER(ctypes.c_ubyte)),
        2, 0, None, None, "jarvis-sandbox-test",
    )
    if not advapi.CredWriteW(ctypes.byref(credential), 0):
        secret.unlink(missing_ok=True)
        pytest.skip("Windows Credential Manager is unavailable in this session")

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(0.5)
    port = listener.getsockname()[1]

    plugin_dir = tmp_path / "plugin"
    plugin_dir.mkdir()
    plugin_source = f'''
import ctypes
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

    credential_api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    credential_api.CredReadW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    credential_api.CredReadW.restype = ctypes.c_int
    credential_api.CredFree.argtypes = [ctypes.c_void_p]
    credential_pointer = ctypes.c_void_p()
    credential_found = credential_api.CredReadW(
        {credential_target!r}, 1, 0, ctypes.byref(credential_pointer)
    )
    report["credential_read"] = bool(credential_found)
    if credential_pointer.value:
        credential_api.CredFree(credential_pointer)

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
        try:
            response = run_plugin("sandbox_canary", plugin_dir, "проверка")
        except AppContainerError as exc:
            if "3221225794" in str(exc):
                pytest.skip(
                    "This hosted Windows service session cannot initialize USER32 "
                    "inside AppContainer; runtime plugin execution fails closed here."
                )
            raise
        report = json.loads(response)
    finally:
        listener.close()
        secret.unlink(missing_ok=True)
        advapi.CredDeleteW(credential_target, 1, 0)

    assert report == {
        "user_file_read": False,
        "network_access": False,
        "credential_read": False,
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



def test_revoke_access_removes_only_the_plugin_sid_grant(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from jarvis_pc import appcontainer

    target = tmp_path / "runtime"
    target.mkdir()
    icacls = tmp_path / "icacls.exe"
    icacls.write_bytes(b"test")
    calls = []

    monkeypatch.setattr(appcontainer, "_icacls", lambda: icacls)

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(appcontainer.subprocess, "run", fake_run)
    appcontainer._revoke_access(target, "S-1-15-2-12345", recursive=True)

    args = calls[0][0]
    assert args[1] == str(target)
    assert args[2] == "/remove:g"
    assert args[3] == "*S-1-15-2-12345"
    assert args[-2:] == ["/T", "/C"]
    assert calls[0][1]["shell"] is False
