import pytest

from jarvis_pc.app import integration_action_for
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
