"""Lifecycle helpers for per-plugin Windows AppContainer profiles."""
from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")


class AppContainerProfileError(RuntimeError):
    """Raised when a profile cannot be safely removed."""


def delete_plugin_profile(plugin_id: str) -> None:
    """Delete the AppContainer profile and its private data after plugin removal.

    Windows refuses deletion while a process is still using the profile. In that
    case the error is propagated and the installed plugin files are preserved.
    """
    if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
        raise AppContainerProfileError("Некорректный ID профиля AppContainer.")
    if sys.platform != "win32":
        return

    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    delete_profile = userenv.DeleteAppContainerProfile
    delete_profile.argtypes = [ctypes.c_wchar_p]
    delete_profile.restype = ctypes.c_long

    hr = int(delete_profile("JARVISPlugin_" + plugin_id)) & 0xFFFFFFFF
    if hr == 0 or hr == _PROFILE_NOT_FOUND:
        return
    raise AppContainerProfileError(
        "Не удалось удалить профиль AppContainer "
        f"(HRESULT 0x{hr:08X}). Плагин оставлен установленным."
    )



def cleanup_stale_plugin_acl(plugin_id: str, plugin_dir: Path) -> None:
    """Remove this plugin SID's leftover grants after an unclean app shutdown.

    The launcher grants access only to these three locations. Revoke those
    exact SID entries before loading the package on the next application start.
    """
    if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
        raise AppContainerProfileError("Некорректный ID профиля AppContainer.")
    if sys.platform != "win32":
        return

    import os
    import subprocess

    userenv = ctypes.WinDLL("userenv", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.FreeSid.argtypes = [ctypes.c_void_p]
    advapi32.FreeSid.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    profile_name = "JARVISPlugin_" + plugin_id
    create_profile = userenv.CreateAppContainerProfile
    create_profile.argtypes = [
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
        ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_void_p),
    ]
    create_profile.restype = ctypes.c_long
    sid = ctypes.c_void_p()
    hr = int(create_profile(
        profile_name, "J.A.R.V.I.S plugin " + plugin_id,
        "Restricted execution container for a J.A.R.V.I.S plugin",
        None, 0, ctypes.byref(sid),
    ))
    if (hr & 0xFFFFFFFF) == _PROFILE_ALREADY_EXISTS:
        derive_sid = userenv.DeriveAppContainerSidFromAppContainerName
        derive_sid.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
        derive_sid.restype = ctypes.c_long
        hr = int(derive_sid(profile_name, ctypes.byref(sid)))
    if hr < 0 or not sid:
        raise AppContainerProfileError(
            f"Не удалось подготовить SID профиля для очистки ACL (HRESULT 0x{hr & 0xFFFFFFFF:08X})."
        )

    sid_text = ctypes.c_wchar_p()
    try:
        convert_sid = advapi32.ConvertSidToStringSidW
        convert_sid.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
        convert_sid.restype = ctypes.c_int
        if not convert_sid(sid, ctypes.byref(sid_text)):
            raise AppContainerProfileError("Не удалось преобразовать SID профиля AppContainer.")
        system_root = os.environ.get("SystemRoot", r"C:\Windows")
        icacls = Path(system_root) / "System32" / "icacls.exe"
        if not icacls.is_file():
            raise AppContainerProfileError("Не найден системный icacls.exe.")

        runtime_dir = Path(sys.executable).resolve(strict=True).parent
        runner = Path(__file__).with_name("plugin_runner.py").resolve(strict=True)
        local_app_data = Path(os.environ.get(
            "LOCALAPPDATA", str(Path.home() / "AppData" / "Local")
        ))
        container_temp = (
            local_app_data / "Packages" / ("JARVISPlugin_" + plugin_id) / "AC" / "Temp"
        )
        targets = (
            (runtime_dir, True),
            (runner, False),
            (Path(plugin_dir).resolve(strict=True), True),
            (container_temp, True),
        )
        for target, recursive in targets:
            if not target.exists():
                continue
            args = [str(icacls), str(target), "/remove:g", "*" + sid_text.value]
            if recursive:
                args.extend(["/T", "/C"])
            try:
                result = subprocess.run(
                    args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=60, check=False, shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise AppContainerProfileError(
                    f"Не удалось очистить остаточные ACL AppContainer: {type(exc).__name__}."
                ) from exc
            if result.returncode != 0:
                detail = result.stderr.decode("utf-8", "replace")[-500:]
                raise AppContainerProfileError(
                    f"Не удалось очистить остаточные ACL для {target}: {detail}"
                )
    finally:
        if sid_text:
            kernel32.LocalFree(ctypes.cast(sid_text, ctypes.c_void_p))
        advapi32.FreeSid(sid)
