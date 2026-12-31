from pathlib import Path

from jarvis_pc import browser_control


def test_find_browser_uses_registered_executable(monkeypatch, tmp_path):
    executable = tmp_path / "chrome.exe"
    executable.write_bytes(b"")
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(browser_control, "_registry_candidates", lambda key: (executable,))
    monkeypatch.setattr(browser_control, "_known_candidates", lambda key: ())
    assert browser_control.find_browser("chrome") == executable


def test_find_browser_rejects_unknown_browser():
    try:
        browser_control.find_browser("firefox")
    except ValueError as exc:
        assert "Неподдерживаемый браузер" in str(exc)
    else:
        raise AssertionError("Unknown browser should be rejected")


def test_launch_browser_validates_url_before_start(monkeypatch):
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    result = browser_control.launch_browser("chrome", "file:///C:/private.txt")
    assert "только корректные HTTP" in result


def test_launch_browser_uses_argument_list_and_shell_false(monkeypatch, tmp_path):
    executable = tmp_path / "chrome.exe"
    executable.write_bytes(b"")
    calls = []
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(browser_control, "find_browser", lambda key: executable)
    monkeypatch.setattr(
        browser_control.subprocess, "Popen",
        lambda args, **kwargs: calls.append((args, kwargs)),
    )
    result = browser_control.launch_browser("chrome", "https://www.youtube.com/")
    assert "Google Chrome" in result
    assert calls[0][0] == [str(executable), "https://www.youtube.com/"]
    assert calls[0][1]["shell"] is False


def test_command_router_opens_youtube_in_selected_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.browser_control.launch_browser",
        lambda browser, url="about:blank": calls.append((browser, url)) or "Запускаю.",
    )
    result = __import__("jarvis_pc.commands", fromlist=["CommandRouter"]).CommandRouter().handle(
        "открой ютуб в хроме"
    )
    assert calls == [("chrome", "https://www.youtube.com/")]
    assert "Запускаю" in result
