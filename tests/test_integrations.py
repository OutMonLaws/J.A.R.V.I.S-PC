import pytest

from jarvis_pc import integrations


@pytest.mark.parametrize("provider", ["", "dropbox", "GitHub", None])
def test_unknown_provider_is_rejected(provider):
    with pytest.raises(integrations.IntegrationError, match="Неизвестный сервис"):
        integrations.is_connected(provider)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(5, 5), (0, 1), (-10, 1), (5000, 50), (True, 7), ("20", 7), (None, 7)],
)
def test_result_count_is_bounded(value, expected):
    assert integrations._bounded_result_count(value, default=7) == expected


@pytest.mark.parametrize(
    "recipient",
    [
        "person@example.com",
        "person+tag@example.co.uk",
        "not-an-email",
        "person@example.com, victim@example.com",
        "Person <person@example.com>",
        "person@example.com\\r\\nBcc: victim@example.com",
        "",
        None,
    ],
)
def test_email_recipient_validation(recipient):
    if recipient in {"person@example.com", "person+tag@example.co.uk"}:
        assert integrations._validate_email_recipient(recipient) == recipient
    else:
        with pytest.raises(integrations.IntegrationError):
            integrations._validate_email_recipient(recipient)


def test_email_payload_sizes_are_limited_before_api_access():
    with pytest.raises(integrations.IntegrationError, match="200 символов"):
        integrations.send_email("person@example.com", "x" * 201, "body")
    with pytest.raises(integrations.IntegrationError, match="100 000 символов"):
        integrations.send_email("person@example.com", "subject", "x" * 100_001)


def test_calendar_payload_sizes_are_limited_before_api_access():
    with pytest.raises(integrations.IntegrationError, match="200 символов"):
        integrations.create_calendar_event("x" * 201, "2027-01-01T10:00:00+02:00", "2027-01-01T11:00:00+02:00")
    with pytest.raises(integrations.IntegrationError, match="5 000 символов"):
        integrations.create_calendar_event("Meeting", "2027-01-01T10:00:00+02:00", "2027-01-01T11:00:00+02:00", "x" * 5001)
