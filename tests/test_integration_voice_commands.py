import pytest

from jarvis_pc.app import (
    integration_action_for, is_voice_draft_cancel_command,
    parse_voice_datetime, parse_voice_draft_command,
)
from jarvis_pc.integrations import IntegrationError, create_calendar_event, send_email


def test_voice_mail_phrases_map_to_gmail() -> None:
    assert integration_action_for("Проверь почту") == "mail"
    assert integration_action_for("прочитай почту") == "mail"


def test_voice_calendar_phrases_map_to_calendar() -> None:
    assert integration_action_for("Какие у меня сегодня события") == "calendar"
    assert integration_action_for("расписание") == "calendar"


def test_voice_github_phrases_map_to_github() -> None:
    assert integration_action_for("мои репозитории") == "github"
    assert integration_action_for("репозитории GitHub") == "github"


def test_unrecognized_phrase_is_not_an_integration_action() -> None:
    assert integration_action_for("удали файлы") is None


def test_voice_write_commands_open_composers() -> None:
    assert integration_action_for("отправить письмо") == "compose_mail"
    assert integration_action_for("создать событие") == "compose_event"


def test_voice_write_commands_accept_common_variants() -> None:
    assert integration_action_for("напиши письмо") == "compose_mail"
    assert integration_action_for("добавить событие") == "compose_event"


def test_email_send_rejects_missing_recipient_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="адрес получателя"):
        send_email("", "Тема", "Текст")


def test_email_send_rejects_empty_subject_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="тему письма"):
        send_email("person@example.com", "", "Текст")


def test_email_send_rejects_newline_in_recipient_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="адрес получателя"):
        send_email("person@example.com" + chr(13) + chr(10) + "Bcc: other@example.com", "Тема", "Текст")


def test_email_send_rejects_newline_in_subject_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="тему письма"):
        send_email("person@example.com", "Тема" + chr(13) + chr(10) + "Bcc: other@example.com", "Текст")


def test_calendar_create_rejects_empty_title_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="Название события"):
        create_calendar_event("", "2027-01-01T10:00:00+02:00", "2027-01-01T11:00:00+02:00")


def test_calendar_create_rejects_invalid_time_range_before_network_access() -> None:
    with pytest.raises(IntegrationError, match="позже начала"):
        create_calendar_event(
            "Встреча", "2027-01-01T11:00:00+02:00", "2027-01-01T10:00:00+02:00"
        )



@pytest.mark.parametrize(
    ("command", "kind", "expected"),
    [
        ("получатель user@example.com", "email", ("recipient", "user@example.com")),
        ("кому user@example.com", "email", ("recipient", "user@example.com")),
        ("тема письма Встреча", "email", ("subject", "Встреча")),
        ("тема Отчёт", "email", ("subject", "Отчёт")),
        ("текст Добрый день", "email", ("body", "Добрый день")),
        ("название Планёрка", "event", ("summary", "Планёрка")),
        ("начало 15.01.2027 10:30", "event", ("start", "15.01.2027 10:30")),
        ("окончание 15 01 2027 11 30", "event", ("end", "15 01 2027 11 30")),
        ("описание Обсуждение проекта", "event", ("description", "Обсуждение проекта")),
    ],
)
def test_voice_draft_fields_are_parsed(command, kind, expected) -> None:
    assert parse_voice_draft_command(command, kind) == expected


@pytest.mark.parametrize(
    "command",
    [
        "отмена", "отмени", "отмени письмо", "отмени событие",
        "отменить письмо", "отменить событие", "закрыть черновик",
        "отмени черновик", "отменить черновик",
    ],
)
def test_voice_draft_cancel_commands_are_recognized(command) -> None:
    assert is_voice_draft_cancel_command(command)


def test_voice_draft_cancel_parser_rejects_unrelated_commands() -> None:
    assert not is_voice_draft_cancel_command("открой блокнот")
    assert not is_voice_draft_cancel_command("тема отмена")


def test_voice_draft_parser_rejects_unknown_or_empty_fields() -> None:
    assert parse_voice_draft_command("получатель", "email") is None
    assert parse_voice_draft_command("удали письмо", "email") is None
    assert parse_voice_draft_command("начало завтра", "event") == ("start", "завтра")

@pytest.mark.parametrize(
    "command",
    [
        "кому someone@example.com, other@example.com",
        "кому someone@example.com\\r\\nBcc: other@example.com",
        "кому " + "a" * 250 + "@example.com",
        "тема " + "x" * 201,
        "название " + "x" * 201,
        "описание " + "x" * 5001,
        "текст " + "x" * 100001,
    ],
)
def test_voice_draft_parser_rejects_unsafe_or_oversized_fields(command) -> None:
    kind = "event" if command.startswith(("название ", "описание ")) else "email"
    assert parse_voice_draft_command(command, kind) is None


def test_voice_draft_parser_accepts_single_bounded_recipient() -> None:
    assert parse_voice_draft_command("кому person@example.com", "email") == (
        "recipient", "person@example.com"
    )


@pytest.mark.parametrize(
    "value",
    ["15.01.2027 10:30", "15 01 2027 10 30", "15.01.2027 10 30", "15 01 2027 10:30"],
)
def test_voice_datetime_accepts_common_vosk_formats(value) -> None:
    parsed = parse_voice_datetime(value)
    assert parsed is not None
    assert (parsed.day, parsed.month, parsed.year, parsed.hour, parsed.minute) == (
        15, 1, 2027, 10, 30
    )


def test_voice_datetime_rejects_ambiguous_or_invalid_values() -> None:
    assert parse_voice_datetime("завтра утром") is None
    assert parse_voice_datetime("32.01.2027 10:30") is None



from jarvis_pc.speech import audio_error_message


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (RuntimeError("Invalid device ID"), "Микрофон не найден."),
        (RuntimeError("device busy"), "Микрофон занят"),
        (RuntimeError("permission denied"), "Нет доступа к микрофону."),
        (RuntimeError("backend crashed"), "Ошибка микрофона: backend crashed"),
    ],
)
def test_microphone_errors_have_actionable_messages(error, expected) -> None:
    assert audio_error_message(error).startswith(expected)



def test_listener_reopens_microphone_after_temporary_stream_error(
    monkeypatch, tmp_path
) -> None:
    import sys
    import threading
    import types

    from jarvis_pc import speech
    monkeypatch.setitem(sys.modules, "echoff", None)

    model_dir = tmp_path / "vosk-model"
    model_dir.mkdir()
    monkeypatch.setenv("JARVIS_VOSK_MODEL", str(model_dir))
    attempts = []
    stop_event = threading.Event()

    class FakeModel:
        def __init__(self, path):
            self.path = path

    class FakeRecognizer:
        def __init__(self, *args):
            pass

        def PartialResult(self):
            return '{"partial": ""}'

        def AcceptWaveform(self, data):
            return False

        def Result(self):
            return '{"text": ""}'

    class FakeStream:
        def __enter__(self):
            attempts.append("opened")
            if len(attempts) == 1:
                raise OSError("device temporarily unavailable")
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, block_size):
            stop_event.set()
            return (b"\\x00" * block_size * 2, False)

    class FastStopEvent(threading.Event):
        def wait(self, timeout=None):
            return super().wait(0)

    sounddevice = types.ModuleType("sounddevice")
    sounddevice.RawInputStream = lambda **kwargs: FakeStream()
    vosk = types.ModuleType("vosk")
    vosk.Model = FakeModel
    vosk.KaldiRecognizer = FakeRecognizer
    monkeypatch.setitem(sys.modules, "sounddevice", sounddevice)
    monkeypatch.setitem(sys.modules, "vosk", vosk)

    stop_event = FastStopEvent()
    listener = speech.listen_continuously(stop_event)
    event, message = next(listener)
    assert event == "audio_error"
    assert message.startswith("Ошибка микрофона:")
    with pytest.raises(StopIteration):
        next(listener)
    assert len(attempts) == 2


def test_listener_does_not_retry_after_user_stops_it(monkeypatch, tmp_path) -> None:
    import sys
    import threading
    import types

    from jarvis_pc import speech
    monkeypatch.setitem(sys.modules, "echoff", None)

    model_dir = tmp_path / "vosk-model"
    model_dir.mkdir()
    monkeypatch.setenv("JARVIS_VOSK_MODEL", str(model_dir))
    attempts = []

    class FakeModel:
        def __init__(self, path):
            self.path = path

    class FakeStream:
        def __enter__(self):
            attempts.append("opened")
            raise OSError("device unavailable")

        def __exit__(self, exc_type, exc, traceback):
            return False

    class FastStopEvent(threading.Event):
        def wait(self, timeout=None):
            return super().wait(0)

    sounddevice = types.ModuleType("sounddevice")
    sounddevice.RawInputStream = lambda **kwargs: FakeStream()
    vosk = types.ModuleType("vosk")
    vosk.Model = FakeModel
    vosk.KaldiRecognizer = lambda *args: object()
    monkeypatch.setitem(sys.modules, "sounddevice", sounddevice)
    monkeypatch.setitem(sys.modules, "vosk", vosk)

    stop_event = FastStopEvent()
    listener = speech.listen_continuously(stop_event)
    assert next(listener)[0] == "audio_error"
    stop_event.set()
    with pytest.raises(StopIteration):
        next(listener)
    assert len(attempts) == 1



def test_listener_ignores_audio_during_tts_playback(monkeypatch, tmp_path) -> None:
    import sys
    import threading
    import types

    from jarvis_pc import speech
    monkeypatch.setitem(sys.modules, "echoff", None)

    model_dir = tmp_path / "vosk-model"
    model_dir.mkdir()
    monkeypatch.setenv("JARVIS_VOSK_MODEL", str(model_dir))
    stop_event = threading.Event()
    speaking_event = threading.Event()
    speaking_event.set()
    recognizer_calls = []

    class FakeModel:
        def __init__(self, path):
            self.path = path

    class FakeRecognizer:
        def __init__(self, *args):
            pass

        def PartialResult(self):
            return '{"partial": "джарвис"}'

        def AcceptWaveform(self, data):
            recognizer_calls.append("accepted")
            return False

        def Result(self):
            return '{"text": "джарвис"}'

    class FakeStream:
        def __enter__(self):
            self.reads = 0
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def read(self, block_size):
            self.reads += 1
            if self.reads == 2:
                speaking_event.clear()
            elif self.reads == 3:
                stop_event.set()
            return (b"\\x00" * block_size * 2, False)

    sounddevice = types.ModuleType("sounddevice")
    sounddevice.RawInputStream = lambda **kwargs: FakeStream()
    vosk = types.ModuleType("vosk")
    vosk.Model = FakeModel
    vosk.KaldiRecognizer = FakeRecognizer
    monkeypatch.setitem(sys.modules, "sounddevice", sounddevice)
    monkeypatch.setitem(sys.modules, "vosk", vosk)

    listener = speech.listen_continuously(stop_event, speaking_event)
    with pytest.raises(StopIteration):
        next(listener)
    assert recognizer_calls == []


def test_aec_float_samples_convert_to_signed_pcm16() -> None:
    from array import array

    from jarvis_pc.speech import _float_samples_to_pcm16

    converted = array("h")
    converted.frombytes(_float_samples_to_pcm16((-1.0, -0.5, 0.0, 0.5, 1.0)))
    assert converted.tolist() == [-32767, -16384, 0, 16384, 32767]


def test_listener_uses_clean_aec_audio_during_tts(monkeypatch, tmp_path) -> None:
    import sys
    import threading
    import types
    from types import SimpleNamespace

    from jarvis_pc import speech

    model_dir = tmp_path / "vosk-model"
    model_dir.mkdir()
    monkeypatch.setenv("JARVIS_VOSK_MODEL", str(model_dir))
    stop_event = threading.Event()
    speaking_event = threading.Event()
    speaking_event.set()
    recognizer_audio = []

    class FakeModel:
        def __init__(self, path):
            self.path = path

    class FakeRecognizer:
        def __init__(self, *args):
            pass

        def PartialResult(self):
            return '{"partial": "джарвис"}'

        def AcceptWaveform(self, data):
            recognizer_audio.append(data)
            return False

        def Result(self):
            return '{"text": ""}'

    class FakeCapture:
        def __init__(self, config, on_frame, console_diagnostics=False):
            self.on_frame = on_frame

        def start(self):
            self.on_frame(SimpleNamespace(
                microphone_present=True,
                microphone_clean=(0.25,) * 960,
                state=SimpleNamespace(
                    echo_path_ready=True,
                    echo_suppression_db=12.5,
                ),
            ))

        def raise_if_failed(self):
            pass

        def stop(self):
            pass

    sounddevice = types.ModuleType("sounddevice")
    vosk = types.ModuleType("vosk")
    vosk.Model = FakeModel
    vosk.KaldiRecognizer = FakeRecognizer
    echoff = types.ModuleType("echoff")
    echoff.AecCapture = FakeCapture
    echoff.AecConfig = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "sounddevice", sounddevice)
    monkeypatch.setitem(sys.modules, "vosk", vosk)
    monkeypatch.setitem(sys.modules, "echoff", echoff)

    listener = speech.listen_continuously(stop_event, speaking_event)
    assert next(listener)[0] == "aec_starting"
    assert next(listener)[0] == "aec_ready"
    assert next(listener)[0] == "wake"
    assert recognizer_audio
    assert len(recognizer_audio[0]) == 960 * 2
    stop_event.set()
    with pytest.raises(StopIteration):
        next(listener)


@pytest.mark.parametrize(
    ("deadline", "now", "expired"),
    [
        (0.0, 100.0, False),
        (10.0, 9.99, False),
        (10.0, 10.0, True),
        (10.0, 11.0, True),
    ],
)
def test_voice_command_deadline_expiration(deadline, now, expired) -> None:
    from jarvis_pc.speech import command_deadline_expired

    assert command_deadline_expired(deadline, now) is expired
