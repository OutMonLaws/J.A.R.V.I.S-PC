"""Lifecycle helpers for per-plugin Windows AppContainer profiles."""
from __future__ import annotations

import ctypes
import re
import sys
from pathlib import Path

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
_PROFILE_NOT_FOUND = 0x80070490  # HRESULT_FROM_WIN32(ERROR_NOT_FOUND)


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
