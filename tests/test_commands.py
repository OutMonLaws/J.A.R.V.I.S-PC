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
