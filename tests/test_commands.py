from jarvis_pc.commands import CommandRouter


def test_help_is_available_offline() -> None:
    result = CommandRouter().handle("помощь")
    assert "открой блокнот" in result
    assert "открой настройки" in result


def test_time_command_returns_local_time() -> None:
    result = CommandRouter().handle("время")
    assert "Локальное время:" in result


def test_date_command_returns_local_date() -> None:
    result = CommandRouter().handle("дата")
    assert "Сегодня:" in result


def test_unknown_command_is_rejected() -> None:
    result = CommandRouter().handle("удали все файлы")
    assert "Неизвестная команда" in result


def test_whitespace_is_normalized() -> None:
    result = CommandRouter().handle("  СКОЛЬКО   ВРЕМЕНИ  ")
    assert "Локальное время:" in result


def test_system_executable_uses_absolute_windows_system_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("SystemRoot", str(tmp_path))

    executable = CommandRouter._system_executable("PING.EXE")

    assert executable == str(tmp_path / "System32" / "PING.EXE")


def test_command_sequence_runs_allowlisted_steps_in_order(monkeypatch) -> None:
    router = CommandRouter()
    calls = []

    def fake_handle(command: str) -> str:
        calls.append(command)
        return f"done: {command}"

    monkeypatch.setattr(router, "handle", fake_handle)
    result = router.handle_sequence("открой блокнот, затем открой калькулятор, потом открой проводник")

    assert calls == ["открой блокнот", "открой калькулятор", "открой проводник"]
    assert "Цепочка выполнена" in result


def test_command_sequence_stops_at_first_failed_step(monkeypatch) -> None:
    router = CommandRouter()
    calls = []

    def fake_handle(command: str) -> str:
        calls.append(command)
        if command == "сломай всё":
            return "Неизвестная команда."
        return "Выполнено."

    monkeypatch.setattr(router, "handle", fake_handle)
    result = router.handle_sequence("открой блокнот, затем сломай всё, потом открой проводник")

    assert calls == ["открой блокнот", "сломай всё"]
    assert "остановлена на шаге 2" in result


def test_command_sequence_accepts_spoken_connectors_without_commas(monkeypatch) -> None:
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(router, "handle", lambda command: calls.append(command) or "Выполнено.")

    result = router.handle_sequence("открой блокнот затем открой калькулятор потом открой проводник")

    assert calls == ["открой блокнот", "открой калькулятор", "открой проводник"]
    assert "Цепочка выполнена" in result


def test_command_sequence_accepts_after_that_connector(monkeypatch) -> None:
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(router, "handle", lambda command: calls.append(command) or "Выполнено.")

    router.handle_sequence("открой блокнот, после этого открой калькулятор")

    assert calls == ["открой блокнот", "открой калькулятор"]


def test_command_sequence_accepts_spoken_connectors_without_commas(monkeypatch) -> None:
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(router, "handle", lambda command: calls.append(command) or "Выполнено.")

    result = router.handle_sequence("открой блокнот затем открой калькулятор потом открой проводник")

    assert calls == ["открой блокнот", "открой калькулятор", "открой проводник"]
    assert "Цепочка выполнена" in result


def test_command_sequence_accepts_after_that_connector(monkeypatch) -> None:
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(router, "handle", lambda command: calls.append(command) or "Выполнено.")

    router.handle_sequence("открой блокнот, после этого открой калькулятор")

    assert calls == ["открой блокнот", "открой калькулятор"]


def test_command_sequence_rejects_more_than_eight_steps() -> None:
    command = " затем ".join(["открой блокнот"] * 9)
    result = CommandRouter().handle_sequence(command)
    assert "не более 8" in result


def test_youtube_open_command_is_supported(monkeypatch) -> None:
    opened = []
    monkeypatch.setattr("jarvis_pc.commands.webbrowser.open", lambda url: opened.append(url))
    result = CommandRouter().handle("открой ютуб")
    assert opened == ["https://www.youtube.com/"]
    assert "YouTube" in result


def test_router_has_safe_default_browser_preference() -> None:
    router = CommandRouter()
    assert router.preferred_browser == ""


def test_youtube_uses_configured_browser(monkeypatch) -> None:
    router = CommandRouter()
    router.preferred_browser = "chrome"
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.commands.browser_control.launch_browser",
        lambda browser, url="about:blank": calls.append((browser, url)) or "Запускаю Google Chrome.",
    )

    result = router.handle("открой ютуб")

    assert calls == [("chrome", "https://www.youtube.com/")]
    assert "Google Chrome" in result


def test_generic_browser_uses_configured_browser(monkeypatch) -> None:
    router = CommandRouter()
    router.preferred_browser = "yandex"
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.commands.browser_control.launch_browser",
        lambda browser, url="about:blank": calls.append((browser, url)) or "Запускаю Яндекс Браузер.",
    )

    result = router.handle("открой браузер")

    assert calls == [("yandex", "about:blank")]
    assert "Яндекс" in result



def test_router_routes_page_find_and_text_entry(monkeypatch):
    router = CommandRouter()
    router.preferred_browser = "chrome"
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.browser_control.control_browser",
        lambda browser, action, text=None: calls.append((browser, action, text)) or "Выполнено.",
    )

    assert router.handle("найди на странице политика конфиденциальности") == "Выполнено."
    assert router.handle("введи текст привет мир") == "Выполнено."
    assert calls == [
        ("chrome", "find_text", "политика конфиденциальности"),
        ("chrome", "type_text", "привет мир"),
    ]



def test_router_preserves_text_case_for_browser_entry(monkeypatch):
    router = CommandRouter()
    router.preferred_browser = "chrome"
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.browser_control.control_browser",
        lambda browser, action, text=None: calls.append((action, text)) or "Выполнено.",
    )

    router.handle("Введи текст Привет, J.A.R.V.I.S!")
    router.handle("Найди на странице Privacy Policy")

    assert calls == [
        ("type_text", "Привет, J.A.R.V.I.S!"),
        ("find_text", "Privacy Policy"),
    ]



def test_router_preserves_case_in_direct_url(monkeypatch):
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.commands.browser_control.open_destination",
        lambda browser, destination: calls.append((browser, destination)) or "Открыто.",
    )

    router.handle("Открой https://example.com/CaseSensitive/Path?Token=AbC")

    assert calls == [
        ("", "https://example.com/CaseSensitive/Path?Token=AbC")
    ]


def test_router_preserves_case_in_site_and_web_search(monkeypatch):
    router = CommandRouter()
    calls = []
    monkeypatch.setattr(
        "jarvis_pc.commands.browser_control.open_destination",
        lambda browser, destination: calls.append((browser, destination)) or "Открыто.",
    )
    monkeypatch.setattr(
        "jarvis_pc.commands.browser_control.search_web",
        lambda browser, query: calls.append((browser, query)) or "Найдено.",
    )

    router.handle("Открой сайт Example.com/SomePath")
    router.handle("Загугли J.A.R.V.I.S Python API")

    assert calls == [
        ("", "Example.com/SomePath"),
        ("", "J.A.R.V.I.S Python API"),
    ]
