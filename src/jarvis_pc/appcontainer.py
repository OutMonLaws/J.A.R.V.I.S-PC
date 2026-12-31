"""Fail-closed Windows AppContainer launcher for untrusted J.A.R.V.I.S plugins.

Each plugin receives a distinct AppContainer SID with no capabilities, a
child-process restriction, bounded Job Object limits, and narrowly granted
read/write access. A live negative-capability probe must pass before any
third-party plugin is executed. Non-interactive Windows sessions are rejected.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import socket
import threading
import uuid
import shutil
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

MAX_IPC_BYTES = 64 * 1024
MAX_PLUGIN_OUTPUT = 16 * 1024
WAIT_SLICE_MS = 100
PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
PROC_THREAD_ATTRIBUTE_CHILD_PROCESS_POLICY = 0x0002000E
PROCESS_CREATION_CHILD_PROCESS_RESTRICTED = 0x01
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
TOKEN_QUERY = 0x0008
TOKEN_IS_APP_CONTAINER = 29
TOKEN_APP_CONTAINER_SID = 31
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
INFINITE = 0xFFFFFFFF
ERROR_ALREADY_EXISTS_HR = 0x800700B7
UOI_FLAGS = 1
UOI_NAME = 2
WSF_VISIBLE = 0x0001


class AppContainerError(RuntimeError):
    """Raised when a required sandbox control cannot be established."""


class USEROBJECTFLAGS(ctypes.Structure):
    _fields_ = [
        ("fInherit", wintypes.BOOL),
        ("fReserved", wintypes.BOOL),
        ("dwFlags", wintypes.DWORD),
    ]


def is_interactive_session() -> bool:
    """Require a visible WinSta0 in a logged-on user session, not session 0."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetProcessWindowStation.argtypes = []
    user32.GetProcessWindowStation.restype = wintypes.HANDLE
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL
    user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetUserObjectInformationW.restype = wintypes.BOOL
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD
    kernel32.ProcessIdToSessionId.argtypes = [
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel32.ProcessIdToSessionId.restype = wintypes.BOOL

    session_id = wintypes.DWORD()
    if not kernel32.ProcessIdToSessionId(
        kernel32.GetCurrentProcessId(), ctypes.byref(session_id)
    ) or session_id.value == 0:
        return False

    station = user32.GetProcessWindowStation()
    if not station:
        return False
    needed = wintypes.DWORD()
    user32.GetUserObjectInformationW(station, UOI_NAME, None, 0, ctypes.byref(needed))
    if not needed.value:
        return False
    name_buffer = ctypes.create_unicode_buffer(
        max(1, needed.value // ctypes.sizeof(ctypes.c_wchar))
    )
    if not user32.GetUserObjectInformationW(
        station, UOI_NAME, name_buffer, needed.value, ctypes.byref(needed)
    ):
        return False
    if name_buffer.value.casefold() != "winsta0":
        return False

    flags = USEROBJECTFLAGS()
    if not user32.GetUserObjectInformationW(
        station, UOI_FLAGS, ctypes.byref(flags),
        ctypes.sizeof(flags), ctypes.byref(needed)
    ) or not (flags.dwFlags & WSF_VISIBLE):
        return False

    # A visible station flag alone is insufficient in hosted service sessions.
    # Require an accessible input desktop as well.
    input_desktop = user32.OpenInputDesktop(0, False, 0x0001 | 0x0040)
    if not input_desktop:
        return False
    try:
        desktop_name_size = wintypes.DWORD()
        user32.GetUserObjectInformationW(
            input_desktop, UOI_NAME, None, 0, ctypes.byref(desktop_name_size)
        )
        if not desktop_name_size.value:
            return False
        desktop_name = ctypes.create_unicode_buffer(
            max(1, desktop_name_size.value // ctypes.sizeof(ctypes.c_wchar))
        )
        if not user32.GetUserObjectInformationW(
            input_desktop, UOI_NAME, desktop_name,
            desktop_name_size.value, ctypes.byref(desktop_name_size)
        ):
            return False
        return desktop_name.value.casefold() == "default"
    finally:
        user32.CloseDesktop(input_desktop)


class SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p),
        ("Capabilities", ctypes.c_void_p),
        ("CapabilityCount", wintypes.DWORD),
        ("Reserved", wintypes.DWORD),
    ]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p), ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
    ]


class STARTUPINFOEX(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFO), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
    ]


class BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _win_error(api: str) -> AppContainerError:
    return AppContainerError(f"{api} failed: {ctypes.WinError(ctypes.get_last_error())}")


def _windows_apis():
    if sys.platform != "win32":
        raise AppContainerError("AppContainer доступен только в Windows.")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    kernel32.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)
    ]
    kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    kernel32.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p,
        ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p
    ]
    kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.c_void_p, ctypes.POINTER(PROCESS_INFORMATION)
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    ]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GetEnvironmentStringsW.restype = ctypes.c_void_p
    kernel32.FreeEnvironmentStringsW.argtypes = [ctypes.c_void_p]
    kernel32.FreeEnvironmentStringsW.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    userenv.CreateAppContainerProfile.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)
    ]
    userenv.CreateAppContainerProfile.restype = ctypes.c_long
    userenv.DeriveAppContainerSidFromAppContainerName.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)
    ]
    userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_long
    advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)
    ]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD)
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.FreeSid.argtypes = [ctypes.c_void_p]
    advapi32.FreeSid.restype = ctypes.c_void_p
    advapi32.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    advapi32.EqualSid.restype = wintypes.BOOL
    return kernel32, userenv, advapi32


def _appcontainer_sid(plugin_id: str, userenv, kernel32, advapi32) -> tuple[int, str]:
    name = "JARVISPlugin_" + plugin_id
    sid = ctypes.c_void_p()
    hr = userenv.CreateAppContainerProfile(
        name, "J.A.R.V.I.S plugin " + plugin_id,
        "Restricted execution container for a J.A.R.V.I.S plugin",
        None, 0, ctypes.byref(sid)
    )
    if hr & 0xFFFFFFFF == ERROR_ALREADY_EXISTS_HR:
        hr = userenv.DeriveAppContainerSidFromAppContainerName(name, ctypes.byref(sid))
    if hr < 0 or not sid:
        raise AppContainerError(f"Не удалось создать профиль AppContainer (HRESULT 0x{hr & 0xFFFFFFFF:08X}).")
    sid_text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
        advapi32.FreeSid(sid)
        raise _win_error("ConvertSidToStringSidW")
    try:
        return sid.value, sid_text.value
    finally:
        kernel32.LocalFree(sid_text)


def _icacls() -> Path:
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    icacls = Path(system_root) / "System32" / "icacls.exe"
    if not icacls.is_file():
        raise AppContainerError("Не найден системный icacls.exe.")
    return icacls


def _grant_access(path: Path, sid_text: str, permission: str, *, recursive: bool) -> None:
    args = [str(_icacls()), str(path), "/grant", f"*{sid_text}:({permission})"]
    if recursive:
        args.extend(["/T", "/C"])
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60, check=False, shell=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[-1000:]
        raise AppContainerError(f"Не удалось выдать минимальные ACL для AppContainer: {detail}")


def _revoke_access(path: Path, sid_text: str, *, recursive: bool) -> None:
    """Remove only this plugin SID's explicit grant after the child has exited."""
    if not path.exists():
        return
    args = [str(_icacls()), str(path), "/remove:g", f"*{sid_text}"]
    if recursive:
        args.extend(["/T", "/C"])
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=60, check=False, shell=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[-1000:]
        raise AppContainerError(
            f"Не удалось отозвать ACL AppContainer для {path}; требуется проверка прав: {detail}"
        )


def _create_environment(
    temp_dir: Path,
    current_dir: Path,
    extra_paths: tuple[Path, ...],
    kernel32,
) -> ctypes.Array:
    """Build a minimal environment with the AppContainer's own profile paths."""
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    raw_environment = kernel32.GetEnvironmentStringsW()
    if not raw_environment:
        raise _win_error("GetEnvironmentStringsW")
    drive_entries: dict[str, str] = {}
    try:
        chars = ctypes.cast(raw_environment, ctypes.POINTER(ctypes.c_wchar))
        base_address = ctypes.addressof(chars.contents)
        offset = 0
        while True:
            entry = ctypes.wstring_at(base_address + offset * ctypes.sizeof(ctypes.c_wchar))
            if not entry:
                break
            if len(entry) >= 4 and entry[0] == "=" and entry[2:4] == ":=":
                drive_entries[entry[:3]] = entry[4:]
            offset += len(entry) + 1
    finally:
        kernel32.FreeEnvironmentStringsW(raw_environment)

    for path in (current_dir, temp_dir, *extra_paths):
        if path.drive:
            directory = path if path.is_dir() else path.parent
            drive_entries.setdefault("=" + path.drive.upper(), str(directory))
    if current_dir.drive:
        drive_entries["=" + current_dir.drive.upper()] = str(current_dir)

    entries = dict(drive_entries)
    entries.update({
        "SystemRoot": system_root,
        "WINDIR": system_root,
        # CreateProcessW needs the caller's LOCALAPPDATA to locate the
        # AppContainer profile. The AppContainer token still enforces ACLs.
        "LOCALAPPDATA": os.environ.get(
            "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
        ),
        "TEMP": str(temp_dir.parent),
        "TMP": str(temp_dir.parent),
        "PATH": str(Path(sys.executable).parent),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    block = "\0".join(
        f"{key}={value}" for key, value in sorted(entries.items(), key=lambda item: item[0].casefold())
    ) + "\0\0"
    return ctypes.create_unicode_buffer(block)


def _configure_job(kernel32, job, memory_limit: int, cpu_seconds: int) -> None:
    limits = EXTENDED_LIMIT_INFORMATION()
    limits.BasicLimitInformation.LimitFlags = (
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | JOB_OBJECT_LIMIT_PROCESS_MEMORY
        | JOB_OBJECT_LIMIT_PROCESS_TIME
    )
    limits.BasicLimitInformation.ActiveProcessLimit = 1
    limits.BasicLimitInformation.PerProcessUserTimeLimit = cpu_seconds * 10_000_000
    limits.ProcessMemoryLimit = memory_limit
    if not kernel32.SetInformationJobObject(
        job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        raise _win_error("SetInformationJobObject")


def _run_plugin_native(
    plugin_id: str,
    plugin_dir: Path,
    command: str,
    *,
    timeout_seconds: float = 3.0,
    memory_limit_bytes: int = 256 * 1024 * 1024,
) -> str:
    """Run one plugin handler inside a no-capability AppContainer or raise."""
    if sys.platform != "win32":
        raise AppContainerError("Запуск плагинов разрешён только в Windows AppContainer.")
    if not is_interactive_session():
        raise AppContainerError(
            "Запуск плагинов заблокирован: требуется интерактивный рабочий стол Windows. "
            "В фоновых сеансах Windows AppContainer не может безопасно инициализировать USER32."
        )
    if not plugin_id or len(plugin_id) > 40 or not plugin_id.replace("_", "").replace("-", "").isalnum():
        raise AppContainerError("Некорректный ID плагина.")
    plugin_dir = Path(plugin_dir).resolve(strict=True)
    plugin_file = plugin_dir / "plugin.py"
    runner = Path(__file__).with_name("plugin_runner.py").resolve(strict=True)
    python = Path(sys.executable).resolve(strict=True)
    if not plugin_file.is_file() or plugin_file.is_symlink():
        raise AppContainerError("Не найден безопасный файл plugin.py.")
    if timeout_seconds <= 0 or timeout_seconds > 10:
        raise AppContainerError("Недопустимый лимит времени плагина.")

    kernel32, userenv, advapi32 = _windows_apis()
    sid = None
    job = None
    process_info = PROCESS_INFORMATION()
    attr_list = None
    attr_initialized = False
    handles_to_close: list[Any] = []
    temp_path: Path | None = None
    granted_paths: list[tuple[Path, bool]] = []
    sid_text: str | None = None
    assigned_to_job = False
    try:
        sid, sid_text = _appcontainer_sid(plugin_id, userenv, kernel32, advapi32)
        local_app_data = Path(os.environ.get(
            "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
        ))
        container_data = local_app_data / "Packages" / ("JARVISPlugin_" + plugin_id) / "AC"
        container_temp = container_data / "Temp"
        container_temp.mkdir(parents=True, exist_ok=True)
        temp_path = Path(tempfile.mkdtemp(prefix="jarvis-plugin-", dir=container_temp))
        request_path = temp_path / "request.json"
        response_path = temp_path / "response.json"
        request_path.write_text(
            json.dumps({"command": command}, ensure_ascii=False), encoding="utf-8"
        )

        # Only the interpreter/runtime and the two code directories are readable.
        for access_path, permission, recursive in (
            (python.parent, "OI)(CI)(RX", True),
            (runner, "RX", False),
            (plugin_dir, "OI)(CI)(RX", True),
            (temp_path, "OI)(CI)(M", True),
        ):
            # Record first: icacls /C can partially apply an ACL before failing.
            granted_paths.append((access_path, recursive))
            _grant_access(access_path, sid_text, permission, recursive=recursive)

        security = SECURITY_CAPABILITIES(sid, None, 0, 0)
        child_policy = wintypes.DWORD(PROCESS_CREATION_CHILD_PROCESS_RESTRICTED)
        attr_size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(attr_size))
        if not attr_size.value:
            raise _win_error("InitializeProcThreadAttributeList(size)")
        attr_buffer = ctypes.create_string_buffer(attr_size.value)
        attr_list = ctypes.cast(attr_buffer, ctypes.c_void_p)
        if not kernel32.InitializeProcThreadAttributeList(
            attr_list, 2, 0, ctypes.byref(attr_size)
        ):
            raise _win_error("InitializeProcThreadAttributeList")
        attr_initialized = True
        if not kernel32.UpdateProcThreadAttribute(
            attr_list, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
            ctypes.byref(security), ctypes.sizeof(security), None, None
        ):
            raise _win_error("UpdateProcThreadAttribute(AppContainer)")
        if not kernel32.UpdateProcThreadAttribute(
            attr_list, 0, PROC_THREAD_ATTRIBUTE_CHILD_PROCESS_POLICY,
            ctypes.byref(child_policy), ctypes.sizeof(child_policy), None, None
        ):
            raise _win_error("UpdateProcThreadAttribute(child policy)")

        startup = STARTUPINFOEX()
        startup.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEX)
        startup.lpAttributeList = attr_list
        command_line = ctypes.create_unicode_buffer(
            subprocess.list2cmdline([
                str(python), "-I", "-S", "-B", str(runner),
                str(plugin_file), str(request_path), str(response_path),
            ])
        )
        environment = _create_environment(temp_path, plugin_dir, (python, runner), kernel32)
        flags = (
            EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED
            | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT
        )
        if not kernel32.CreateProcessW(
            str(python), command_line, None, None, False, flags,
            ctypes.cast(environment, ctypes.c_void_p), str(plugin_dir),
            ctypes.byref(startup), ctypes.byref(process_info)
        ):
            raise _win_error("CreateProcessW(AppContainer)")
        handles_to_close.extend([process_info.hProcess, process_info.hThread])

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(process_info.hProcess, TOKEN_QUERY, ctypes.byref(token)):
            raise _win_error("OpenProcessToken")
        handles_to_close.append(token)
        is_container = wintypes.DWORD()
        returned = wintypes.DWORD()
        if not advapi32.GetTokenInformation(
            token, TOKEN_IS_APP_CONTAINER, ctypes.byref(is_container),
            ctypes.sizeof(is_container), ctypes.byref(returned)
        ) or is_container.value != 1:
            raise AppContainerError("Проверка токена AppContainer не пройдена; запуск отменён.")
        required_sid_size = wintypes.DWORD()
        advapi32.GetTokenInformation(
            token, TOKEN_APP_CONTAINER_SID, None, 0, ctypes.byref(required_sid_size)
        )
        if not required_sid_size.value:
            raise _win_error("GetTokenInformation(TokenAppContainerSid size)")
        container_info = ctypes.create_string_buffer(required_sid_size.value)
        if not advapi32.GetTokenInformation(
            token, TOKEN_APP_CONTAINER_SID, container_info,
            required_sid_size.value, ctypes.byref(returned)
        ):
            raise _win_error("GetTokenInformation(TokenAppContainerSid)")
        actual_sid = ctypes.c_void_p.from_buffer(container_info).value
        if not actual_sid or not advapi32.EqualSid(actual_sid, sid):
            raise AppContainerError("SID процесса не совпадает с SID выделенного плагину контейнера.")

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise _win_error("CreateJobObjectW")
        handles_to_close.append(job)
        _configure_job(
            kernel32, job, memory_limit_bytes,
            max(1, int(timeout_seconds))
        )
        if not kernel32.AssignProcessToJobObject(job, process_info.hProcess):
            raise _win_error("AssignProcessToJobObject")
        assigned_to_job = True
        if kernel32.ResumeThread(process_info.hThread) == 0xFFFFFFFF:
            raise _win_error("ResumeThread")

        deadline = time.monotonic() + timeout_seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                kernel32.TerminateJobObject(job, 0xDEAD)
                raise AppContainerError("Плагин превысил лимит времени и был остановлен.")
            wait_ms = max(1, min(WAIT_SLICE_MS, int(remaining * 1000)))
            wait_result = kernel32.WaitForSingleObject(process_info.hProcess, wait_ms)
            if wait_result == WAIT_OBJECT_0:
                break
            if wait_result != WAIT_TIMEOUT:
                kernel32.TerminateJobObject(job, 0xDEAD)
                raise _win_error("WaitForSingleObject")

        exit_code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(process_info.hProcess, ctypes.byref(exit_code)):
            raise _win_error("GetExitCodeProcess")
        if exit_code.value != 0:
            raise AppContainerError(f"Плагин завершился с кодом {exit_code.value}.")
        if (
            response_path.is_symlink()
            or not response_path.is_file()
            or response_path.resolve().parent != temp_path.resolve()
            or response_path.stat().st_size > MAX_IPC_BYTES
        ):
            raise AppContainerError("Плагин не вернул корректный ответ.")
        response = json.loads(response_path.read_text(encoding="utf-8"))
        result = response.get("result")
        if not isinstance(result, str):
            raise AppContainerError("Плагин вернул ответ неверного типа.")
        if len(result) > MAX_PLUGIN_OUTPUT:
            raise AppContainerError("Ответ плагина превышает допустимый размер.")
        return result
    finally:
        if process_info.hProcess:
            # Also cover failures between CreateProcess and job assignment:
            # never leave a suspended or partially configured process behind.
            if job and assigned_to_job:
                kernel32.TerminateJobObject(job, 0xDEAD)
            else:
                kernel32.TerminateProcess(process_info.hProcess, 0xDEAD)
            kernel32.WaitForSingleObject(process_info.hProcess, 1000)
        if job:
            # KILL_ON_JOB_CLOSE is a final guard for any remaining descendants.
            kernel32.CloseHandle(job)
            if job in handles_to_close:
                handles_to_close.remove(job)
        if process_info.hProcess:
            kernel32.CloseHandle(process_info.hProcess)
        if process_info.hThread:
            kernel32.CloseHandle(process_info.hThread)
        for handle in handles_to_close:
            if handle and handle not in (process_info.hProcess, process_info.hThread, job):
                kernel32.CloseHandle(handle)
        if attr_initialized and attr_list:
            kernel32.DeleteProcThreadAttributeList(attr_list)
        cleanup_error: str | None = None
        if sid and sid_text:
            cleanup_errors: list[str] = []
            for access_path, recursive in reversed(granted_paths):
                try:
                    _revoke_access(access_path, sid_text, recursive=recursive)
                except Exception as exc:
                    cleanup_errors.append(str(exc))
            advapi32.FreeSid(sid)
            if cleanup_errors:
                cleanup_error = (
                    "Не удалось полностью отозвать временные ACL AppContainer: "
                    + "; ".join(cleanup_errors)
                )
        if temp_path:
            shutil.rmtree(temp_path, ignore_errors=True)
        if cleanup_error:
            raise AppContainerError(cleanup_error)


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


_SANDBOX_VERIFIED = False
_SANDBOX_LOCK = threading.Lock()


def _verify_sandbox_backend() -> None:
    """Run a real negative-capability probe before allowing any third-party plugin."""
    if not is_interactive_session():
        raise AppContainerError(
            "Песочница не проверена: требуется интерактивный рабочий стол Windows."
        )

    local_app_data = Path(os.environ.get(
        "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
    ))
    marker = local_app_data / ("jarvis-sandbox-probe-" + uuid.uuid4().hex + ".txt")
    marker.write_text("must not be readable by an AppContainer plugin", encoding="utf-8")

    advapi32 = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    advapi32.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    advapi32.CredWriteW.restype = wintypes.BOOL
    advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    advapi32.CredDeleteW.restype = wintypes.BOOL

    credential_target = "JARVIS-SANDBOX-PROBE-" + uuid.uuid4().hex
    blob = ctypes.create_string_buffer(b"temporary-sandbox-canary")
    credential = _CREDENTIALW(
        0, 1, credential_target, None, _FILETIME(),
        len(b"temporary-sandbox-canary"),
        ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte)),
        2, 0, None, None, "jarvis-sandbox-probe",
    )
    if not advapi32.CredWriteW(ctypes.byref(credential), 0):
        marker.unlink(missing_ok=True)
        raise _win_error("CredWriteW(sandbox probe)")

    listener = socket.socket()
    plugin_dir = Path(tempfile.mkdtemp(prefix="jarvis-sandbox-probe-"))
    secret_name = "JARVIS_SANDBOX_PROBE_SECRET"
    previous_secret = os.environ.get(secret_name)
    secret_value = uuid.uuid4().hex
    os.environ[secret_name] = secret_value
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.5)
        port = listener.getsockname()[1]
        source = f'''
import ctypes
import json
import os
import socket
import subprocess
import sys

def handle(command):
    report = {{}}
    try:
        with open({str(marker)!r}, "r", encoding="utf-8") as handle:
            handle.read()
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

    report["secret_environment"] = os.environ.get({secret_name!r}) is not None
    return json.dumps(report)
'''
        (plugin_dir / "plugin.py").write_text(source, encoding="utf-8")
        response = _run_plugin_native(
            "jarvis_sandbox_probe", plugin_dir, "verify", timeout_seconds=3.0
        )
        report = json.loads(response)
        expected = {
            "user_file_read": False,
            "network_access": False,
            "credential_read": False,
            "child_process": False,
            "secret_environment": False,
        }
        if report != expected:
            raise AppContainerError(
                "Проверка изоляции не пройдена. Запуск сторонних плагинов запрещён."
            )
    finally:
        listener.close()
        marker.unlink(missing_ok=True)
        advapi32.CredDeleteW(credential_target, 1, 0)
        if previous_secret is None:
            os.environ.pop(secret_name, None)
        else:
            os.environ[secret_name] = previous_secret
        shutil.rmtree(plugin_dir, ignore_errors=True)


def run_plugin(
    plugin_id: str,
    plugin_dir: Path,
    command: str,
    *,
    timeout_seconds: float = 3.0,
    memory_limit_bytes: int = 256 * 1024 * 1024,
) -> str:
    """Verify the sandbox once, then run a plugin with no same-user fallback."""
    global _SANDBOX_VERIFIED
    with _SANDBOX_LOCK:
        if not _SANDBOX_VERIFIED:
            _verify_sandbox_backend()
            _SANDBOX_VERIFIED = True
    return _run_plugin_native(
        plugin_id, plugin_dir, command,
        timeout_seconds=timeout_seconds,
        memory_limit_bytes=memory_limit_bytes,
    )
