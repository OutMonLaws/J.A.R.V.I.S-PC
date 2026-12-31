"""Secure account connections for GitHub, Gmail, and Google Calendar.

Secrets are stored in the operating system credential vault via keyring.
Google OAuth client-secret files are selected locally and are never copied
into the repository.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SERVICE_NAME = "JARVIS-PC"
GITHUB_KEY = "github-token"
GOOGLE_KEY = "google-oauth-token"
GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
]


class IntegrationError(RuntimeError):
    """Raised when an account cannot be connected or accessed."""


def _provider_key(provider: str) -> str:
    """Resolve only explicitly supported provider identifiers."""
    keys = {"github": GITHUB_KEY, "google": GOOGLE_KEY}
    try:
        return keys[provider]
    except (KeyError, TypeError) as exc:
        raise IntegrationError("Неизвестный сервис подключения.") from exc


def _bounded_result_count(value: int, *, default: int, maximum: int = 50) -> int:
    """Keep API list requests within a small, predictable resource budget."""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(1, min(value, maximum))


def _validate_email_recipient(recipient: str) -> str:
    """Accept exactly one RFC-style addr-spec, not a display/list header."""
    from email.headerregistry import Address

    if not isinstance(recipient, str):
        raise IntegrationError("Укажите один корректный адрес получателя.")
    candidate = recipient.strip()
    if not candidate or any(char in candidate for char in "\\r\\n,;< >".replace(" ", "")):
        raise IntegrationError("Укажите один адрес получателя без дополнительных адресов.")
    try:
        parsed = Address(addr_spec=candidate)
    except (TypeError, ValueError) as exc:
        raise IntegrationError("Укажите корректный адрес получателя.") from exc
    if parsed.addr_spec != candidate or "@" not in parsed.addr_spec:
        raise IntegrationError("Укажите корректный адрес получателя.")
    return parsed.addr_spec


def _keyring():
    try:
        import keyring
        return keyring
    except ImportError as exc:
        raise IntegrationError("Модуль защищённого хранилища не установлен.") from exc


def _save_secret(key: str, value: str) -> None:
    try:
        _keyring().set_password(SERVICE_NAME, key, value)
    except Exception as exc:
        raise IntegrationError(f"Не удалось сохранить данные в хранилище Windows: {exc}") from exc


def _read_secret(key: str) -> str | None:
    try:
        return _keyring().get_password(SERVICE_NAME, key)
    except Exception as exc:
        raise IntegrationError(f"Не удалось прочитать хранилище Windows: {exc}") from exc


def disconnect(provider: str) -> None:
    key = _provider_key(provider)
    try:
        _keyring().delete_password(SERVICE_NAME, key)
    except Exception:
        pass


def is_connected(provider: str) -> bool:
    key = _provider_key(provider)
    return bool(_read_secret(key))


def connect_github(token: str) -> str:
    if not isinstance(token, str):
        raise IntegrationError("Токен GitHub должен быть строкой.")
    token = token.strip()
    if not token or len(token) > 512:
        raise IntegrationError("Токен GitHub пуст или превышает допустимую длину.")
    try:
        import requests
        response = requests.get(
            "https://api.github.com/user",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            timeout=12,
        )
        response.raise_for_status()
        login = response.json().get("login")
        if not login:
            raise IntegrationError("GitHub не вернул имя пользователя.")
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Не удалось проверить GitHub: {exc}") from exc
    _save_secret(GITHUB_KEY, token)
    return str(login)


def connect_google(client_file: str) -> str:
    path = Path(client_file)
    if not path.is_file():
        raise IntegrationError("Файл OAuth client credentials не найден.")
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        flow = InstalledAppFlow.from_client_secrets_file(str(path), GOOGLE_SCOPES)
        credentials = flow.run_local_server(
            host="127.0.0.1", port=0, open_browser=True, access_type="offline",
            prompt="consent",
        )
        from googleapiclient.discovery import build
        gmail = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        profile = gmail.users().getProfile(userId="me").execute()
        _save_secret(GOOGLE_KEY, credentials.to_json())
        return str(profile.get("emailAddress", "Google аккаунт подключён"))
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Ошибка авторизации Google: {exc}") from exc


def google_credentials() -> Any:
    raw = _read_secret(GOOGLE_KEY)
    if not raw:
        raise IntegrationError("Сначала подключите Google аккаунт в настройках.")
    try:
        from google.oauth2.credentials import Credentials
        credentials = Credentials.from_authorized_user_info(json.loads(raw), GOOGLE_SCOPES)
        if credentials.expired and credentials.refresh_token:
            from google.auth.transport.requests import Request
            credentials.refresh(Request())
            _save_secret(GOOGLE_KEY, credentials.to_json())
        return credentials
    except Exception as exc:
        raise IntegrationError(f"Не удалось обновить Google авторизацию: {exc}") from exc


def send_email(recipient: str, subject: str, body: str) -> str:
    """Send one plain-text email after the UI has obtained explicit confirmation."""
    recipient = _validate_email_recipient(recipient)
    if not isinstance(subject, str) or not isinstance(body, str):
        raise IntegrationError("Тема и текст письма должны быть строками.")
    subject = subject.strip()
    body = body.strip()
    if not subject or any(char in subject for char in "\\r\\n"):
        raise IntegrationError("Укажите тему письма без переносов строк.")
    if len(subject) > 200:
        raise IntegrationError("Тема письма не должна превышать 200 символов.")
    if not body:
        raise IntegrationError("Текст письма не может быть пустым.")
    if len(body) > 100_000:
        raise IntegrationError("Текст письма не должен превышать 100 000 символов.")
    try:
        import base64
        from email.mime.text import MIMEText
        from googleapiclient.discovery import build

        message = MIMEText(body, _charset="utf-8")
        message["to"] = recipient
        message["subject"] = subject
        encoded = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        service = build("gmail", "v1", credentials=google_credentials(), cache_discovery=False)
        result = service.users().messages().send(
            userId="me", body={"raw": encoded}
        ).execute()
        return str(result.get("id", ""))
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Не удалось отправить письмо: {exc}") from exc


def create_calendar_event(summary: str, start: str, end: str, description: str = "") -> str:
    """Create a calendar event; start/end must be ISO-8601 timestamps with timezone."""
    if not isinstance(summary, str) or not isinstance(start, str) or not isinstance(end, str):
        raise IntegrationError("Название и время события должны быть строками.")
    if not isinstance(description, str):
        raise IntegrationError("Описание события должно быть строкой.")
    summary = summary.strip()
    description = description.strip()
    if not summary:
        raise IntegrationError("Название события не может быть пустым.")
    if len(summary) > 200:
        raise IntegrationError("Название события не должно превышать 200 символов.")
    if len(description) > 5000:
        raise IntegrationError("Описание события не должно превышать 5 000 символов.")
    if not start or not end:
        raise IntegrationError("Необходимо указать начало и окончание события.")
    try:
        from datetime import datetime

        start_dt = datetime.fromisoformat(start)
        end_dt = datetime.fromisoformat(end)
        if start_dt.tzinfo is None or end_dt.tzinfo is None:
            raise IntegrationError("Для события требуется часовой пояс.")
        if end_dt <= start_dt:
            raise IntegrationError("Окончание события должно быть позже начала.")
        from googleapiclient.discovery import build

        event = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_dt.isoformat()},
            "end": {"dateTime": end_dt.isoformat()},
        }
        service = build("calendar", "v3", credentials=google_credentials(), cache_discovery=False)
        result = service.events().insert(calendarId="primary", body=event).execute()
        return str(result.get("id", ""))
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Не удалось создать событие: {exc}") from exc


def list_recent_emails(max_results: int = 5) -> list[dict[str, str]]:
    max_results = _bounded_result_count(max_results, default=5)
    try:
        from googleapiclient.discovery import build
        service = build("gmail", "v1", credentials=google_credentials(), cache_discovery=False)
        result = service.users().messages().list(
            userId="me", maxResults=max_results, q="in:inbox"
        ).execute()
        items = []
        for message in result.get("messages", []):
            details = service.users().messages().get(
                userId="me", id=message["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"],
            ).execute()
            headers = {h["name"].lower(): h["value"] for h in details.get("payload", {}).get("headers", [])}
            items.append({
                "id": message["id"],
                "from": headers.get("from", ""),
                "subject": headers.get("subject", "(без темы)"),
                "date": headers.get("date", ""),
            })
        return items
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Не удалось прочитать Gmail: {exc}") from exc


def list_upcoming_events(max_results: int = 10) -> list[dict[str, str]]:
    max_results = _bounded_result_count(max_results, default=10)
    try:
        from datetime import datetime, timezone
        from googleapiclient.discovery import build
        service = build("calendar", "v3", credentials=google_credentials(), cache_discovery=False)
        now = datetime.now(timezone.utc).isoformat()
        result = service.events().list(
            calendarId="primary", timeMin=now, maxResults=max_results,
            singleEvents=True, orderBy="startTime",
        ).execute()
        events = []
        for event in result.get("items", []):
            start = event.get("start", {}).get("dateTime", event.get("start", {}).get("date", ""))
            events.append({
                "id": event.get("id", ""),
                "summary": event.get("summary", "(без названия)"),
                "start": start,
            })
        return events
    except IntegrationError:
        raise
    except Exception as exc:
        raise IntegrationError(f"Не удалось прочитать календарь: {exc}") from exc


def list_github_repositories(max_results: int = 10) -> list[dict[str, str]]:
    max_results = _bounded_result_count(max_results, default=10)
    token = _read_secret(GITHUB_KEY)
    if not token:
        raise IntegrationError("Сначала подключите GitHub в настройках.")
    try:
        import requests
        response = requests.get(
            "https://api.github.com/user/repos",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            params={"per_page": max(1, min(max_results, 50)), "sort": "updated"},
            timeout=12,
        )
        response.raise_for_status()
        return [
            {
                "name": item.get("full_name", ""),
                "description": item.get("description") or "Без описания",
                "url": item.get("html_url", ""),
            }
            for item in response.json()
        ]
    except Exception as exc:
        raise IntegrationError(f"Не удалось получить репозитории GitHub: {exc}") from exc
