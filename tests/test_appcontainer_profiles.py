import ctypes

from jarvis_pc import appcontainer_profiles


class FakeFunction:
    def __init__(self, callback):
        self.callback = callback
        self.argtypes = None
        self.restype = None

    def __call__(self, *args):
        return self.callback(*args)


class FakeLibrary:
    def __init__(self, **functions):
        for name, callback in functions.items():
            setattr(self, name, FakeFunction(callback))


def test_delete_profile_treats_missing_profile_as_success(monkeypatch):
    userenv = FakeLibrary(
        DeleteAppContainerProfile=lambda name: appcontainer_profiles._PROFILE_NOT_FOUND
    )
    monkeypatch.setattr(appcontainer_profiles.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: userenv, raising=False)

    appcontainer_profiles.delete_plugin_profile("missing_plugin")


def test_stale_acl_cleanup_does_not_create_missing_profile(monkeypatch, tmp_path):
    calls = []

    def derive_sid(name, sid_pointer):
        calls.append(name)
        return appcontainer_profiles._PROFILE_NOT_FOUND

    userenv = FakeLibrary(DeriveAppContainerSidFromAppContainerName=derive_sid)
    advapi32 = FakeLibrary(FreeSid=lambda sid: None)
    kernel32 = FakeLibrary(LocalFree=lambda pointer: None)

    def load_library(name, **kwargs):
        return {
            "userenv": userenv,
            "advapi32": advapi32,
            "kernel32": kernel32,
        }[name]

    monkeypatch.setattr(appcontainer_profiles.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", load_library, raising=False)

    appcontainer_profiles.cleanup_stale_plugin_acl("missing_plugin", tmp_path)

    assert calls == ["JARVISPlugin_missing_plugin"]
