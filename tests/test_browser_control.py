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



def test_open_destination_normalizes_domain_and_uses_selected_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(
        browser_control, "launch_browser",
        lambda browser, url="about:blank": calls.append((browser, url)) or "Открываю.",
    )
    assert browser_control.open_destination("chrome", "example.com") == "Открываю."
    assert calls == [("chrome", "https://example.com")]


def test_open_destination_rejects_credentials_and_non_http_schemes(monkeypatch):
    monkeypatch.setattr(browser_control, "launch_browser", lambda *args: "SHOULD NOT RUN")
    assert "HTTP- и HTTPS" in browser_control.open_destination("chrome", "file:///C:/secret.txt")
    assert "без данных авторизации" in browser_control.open_destination(
        "chrome", "https://user:pass@example.com"
    )


def test_search_web_encodes_query_and_uses_selected_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(
        browser_control, "launch_browser",
        lambda browser, url="about:blank": calls.append((browser, url)) or "Ищу.",
    )
    assert browser_control.search_web("yandex", "python безопасность")
    assert calls == [(
        "yandex",
        "https://yandex.com/search/?text=python+%D0%B1%D0%B5%D0%B7%D0%BE%D0%BF%D0%B0%D1%81%D0%BD%D0%BE%D1%81%D1%82%D1%8C",
    )]


def test_router_routes_site_and_search_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.browser_control.open_destination",
        lambda browser, destination: calls.append(("open", browser, destination)) or "Открываю.",
    )
    monkeypatch.setattr(
        "jarvis_pc.browser_control.search_web",
        lambda browser, query: calls.append(("search", browser, query)) or "Ищу.",
    )
    router = __import__("jarvis_pc.commands", fromlist=["CommandRouter"]).CommandRouter()
    router.preferred_browser = "chrome"
    assert router.handle("открой сайт example.com") == "Открываю."
    assert router.handle("найди в интернете погоду") == "Ищу."
    assert calls == [
        ("open", "chrome", "example.com"),
        ("search", "chrome", "погоду"),
    ]


def test_random_youtube_command_keeps_its_specific_handler(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.browser_control.search_web",
        lambda browser, query: calls.append((browser, query)) or "generic search",
    )
    result = __import__("jarvis_pc.commands", fromlist=["CommandRouter"]).CommandRouter().handle(
        "найди случайное видео на youtube"
    )
    assert "ролик" in result
    assert calls == []



def test_control_browser_sends_expected_hotkey_to_selected_window(monkeypatch):
    calls = []
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(browser_control, "_find_browser_window", lambda key: 123)
    monkeypatch.setattr(browser_control, "_send_hotkey", lambda hwnd, *keys: calls.append((hwnd, keys)))

    class User32:
        @staticmethod
        def SetForegroundWindow(hwnd):
            return True

        @staticmethod
        def GetForegroundWindow():
            return 123

    class Windll:
        user32 = User32()

    monkeypatch.setattr("ctypes.windll", Windll(), raising=False)
    assert "предыдущую страницу" in browser_control.control_browser("chrome", "back")
    assert calls == [(123, (0x12, 0x25))]


def test_control_browser_requires_existing_selected_browser_window(monkeypatch):
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(browser_control, "_find_browser_window", lambda key: None)
    assert "сначала откройте браузер" in browser_control.control_browser("chrome", "back").casefold()


def test_control_browser_rejects_unknown_action(monkeypatch):
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    assert "не поддерживается" in browser_control.control_browser("chrome", "execute")



def test_control_browser_find_text_opens_find_and_types_without_enter(monkeypatch):
    calls = []
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(browser_control, "_find_browser_window", lambda key: 123)
    monkeypatch.setattr(browser_control, "_send_hotkey", lambda hwnd, *keys: calls.append(("hotkey", hwnd, keys)))
    monkeypatch.setattr(browser_control, "_send_text", lambda value, hwnd: calls.append(("text", hwnd, value)))

    class User32:
        @staticmethod
        def SetForegroundWindow(hwnd):
            return True

        @staticmethod
        def GetForegroundWindow():
            return 123

    class Windll:
        user32 = User32()

    monkeypatch.setattr("ctypes.windll", Windll(), raising=False)
    result = browser_control.control_browser("chrome", "find_text", "тестовая фраза")
    assert "Ищу" in result
    assert calls == [("hotkey", 123, (0x11, 0x46)), ("text", 123, "тестовая фраза")]


def test_control_browser_type_text_rejects_control_chars_and_long_text(monkeypatch):
    monkeypatch.setattr(browser_control.platform, "system", lambda: "Windows")
    assert "управляющие символы" in browser_control.control_browser("chrome", "type_text", "a\nb")
    assert "управляющие символы" in browser_control.control_browser("chrome", "type_text", "x" * 501)
