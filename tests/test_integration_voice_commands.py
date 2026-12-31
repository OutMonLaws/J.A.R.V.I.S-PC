from jarvis_pc.app import integration_action_for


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
