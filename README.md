# J.A.R.V.I.S

A modular offline-first desktop assistant for Windows 11.

## Current features

- Animated desktop core with manual activation and standby modes.
- Offline local command router with an explicit allow-list: Notepad, Calculator, File Explorer, Downloads, default browser, Windows Settings, local date/time, and system information.
- Live CPU and RAM utilization monitoring.
- Live network upload and download throughput monitoring.
- Background network latency (ping) monitoring with an offline indicator.
- Timestamped event log.
- Continuous offline wake-word detection and command recognition using Vosk.
- A voice command window automatically returns to wake-word standby after 12 seconds of silence; active partial speech extends the window.
- Local text-to-speech using pyttsx3 and the installed Windows voice.
- Account connection settings for GitHub, Gmail, and Google Calendar.
- Installable .jarvisplugin packages with file-picker and drag-and-drop installation, command routing, and plugin removal.
- GitHub token validation and repository listing; Google OAuth sign-in with recent Gmail message and upcoming Calendar event views. Credentials are stored in the Windows credential vault.

## Voice setup

Install voice dependencies:

```powershell
pip install -e ".[voice,integrations]"
```

Download and extract a Vosk Russian model, then place its folder at
`models/vosk-model-small-ru-0.22`. Alternatively, set the `JARVIS_VOSK_MODEL`
environment variable to the model folder.

When the application starts, it opens the microphone and continuously waits for
the wake phrase **«Джарвис»**. While waiting, Vosk uses a restricted wake-word
grammar rather than transcribing general speech. After the wake phrase is detected,
it switches to full local Russian speech recognition for the next command, then
returns to wake-word mode. The **ОСТАНОВИТЬ ПРОСЛУШИВАНИЕ** button closes the
microphone; it can be restarted from the same button.

Audio recognition and speech output are local; microphone audio is not sent to a cloud service. The current implementation does not include acoustic echo cancellation (AEC), Echoff, WebRTC processing, or AEC calibration. While J.A.R.V.I.S is speaking, recognition is paused; after speech output ends, recognition remains suppressed for 450 ms. This reduces self-triggering but is not equivalent to AEC and does not provide reliable barge-in during playback. If an audio stream fails, the listener reports the problem and retries after a short delay. Stopping listening or closing the app cancels reconnection. Continuous listening uses more power than push-to-talk and requires the app to remain running. Windows microphone privacy permissions must allow desktop apps to access the microphone.


## Account integrations

Open **ПОДКЛЮЧЕНИЯ: GITHUB / GMAIL / CALENDAR** in the main window.

- **GitHub:** create a fine-grained Personal Access Token at
  https://github.com/settings/personal-access-tokens, grant only the repository
  permissions you need, and paste it into the connection prompt. J.A.R.V.I.S
  validates the token before saving it.
- **Gmail and Google Calendar:** in Google Cloud Console, enable Gmail API and
  Google Calendar API, configure the OAuth consent screen, create an OAuth
  Client ID of type **Desktop app**, and download its JSON file. Select that
  file in J.A.R.V.I.S; a Google sign-in page will open. One Google authorization
  connects both services.

After connecting accounts, voice commands are available:
- **«Джарвис» → «Проверь почту»** — shows recent inbox messages.
- **«Джарвис» → «Какие у меня сегодня события»** — shows upcoming Calendar events.
- **«Джарвис» → «Мои репозитории»** — lists GitHub repositories.
- **«Джарвис» → «Отправить письмо»** — opens a draft form. While it is open, say **«Джарвис» → «получатель ...»**, **«тема ...»**, and **«текст ...»** to fill the fields by voice; say **«Джарвис» → «отмени письмо»** to cancel the draft without sending; the form remains editable.
- **«Джарвис» → «Создать событие»** — opens a draft form. While it is open, say **«Джарвис» → «название ...»**, **«начало ...»**, **«окончание ...»**, and **«описание ...»**. Say **«Джарвис» → «отмени событие»** to cancel without creating it. For date/time, speak day, month, year, hour, and minute, e.g. **«15 01 2027 10 30»**; the form remains editable.

Before sending an email or creating a calendar event, J.A.R.V.I.S displays
the complete details and requires a separate **Yes** confirmation. Choosing
**No** or closing the form cancels the action. Google API requests run in a
background worker so the main window stays responsive.

Tokens and OAuth refresh credentials are stored through Windows Credential
Manager using the keyring library. The OAuth JSON file is read locally and is
not copied into the repository. Never commit tokens, OAuth client files, or
credentials to GitHub. Google OAuth may require adding the account as a test
user while the consent screen is in testing mode.

## Installable plugins

J.A.R.V.I.S supports standalone `.jarvisplugin` files. To install one, open
**УПРАВЛЕНИЕ ПЛАГИНАМИ** and select the file, or drag the file onto the main
J.A.R.V.I.S window. Confirm the security prompt. Installed plugin manifests are validated at startup and can be removed from the same plugin screen.
Plugin source code is not imported into the main GUI process. Each plugin gets
its own Windows AppContainer profile and SID. The child process is created with
no network capabilities, an explicit child-process restriction, and a Job
Object that enforces memory, CPU-time, wall-clock, and process-tree cleanup
limits. The process token is checked for AppContainer status and the exact
plugin SID before it is resumed. Only the Python runtime, the selected plugin
files, and its private AppContainer temporary area receive explicit access. Temporary ACL grants are revoked in reverse order after the child exits, including when setup fails part-way through; if ACL revocation itself fails, the invocation reports a hard error instead of silently continuing. On the next startup, J.A.R.V.I.S also removes any leftover ACL grants for each installed plugin SID before loading it; a cleanup failure disables that plugin. Removing an installed plugin also deletes its per-plugin AppContainer profile and private data; if Windows reports that the profile is still in use, removal is aborted and the plugin files are preserved for a later retry.
If any required control fails, the plugin is not launched; there is no
same-user fallback.

Before the first third-party plugin is run in each J.A.R.V.I.S process, a
disposable canary plugin checks that it cannot read a file in the user's
LocalAppData, access a Credential Manager canary, connect to loopback, inherit
a test environment secret, or create a child process. The real plugin remains
blocked unless every probe returns the expected denial. The canary credential
and file are removed after the check.

AppContainer execution requires an interactive Windows desktop. Background
service sessions are rejected because Windows may fail to initialize USER32
for AppContainer processes there. The Windows GitHub Actions runner cannot initialize USER32 inside AppContainer;
the live isolation probe is skipped there after the launcher fails closed.
**The AppContainer implementation is present, but its filesystem/network/
credential isolation still needs a successful test in an interactive Windows
11 session before it should be described as fully verified.** Run
`python -m pytest tests/test_appcontainer.py -q` from a normal signed-in
Windows desktop session to exercise the negative security tests.

A package is a ZIP archive renamed to `.jarvisplugin`. Version 1 accepts exactly
two files at its root:

```text
manifest.json
plugin.py
```

Example `manifest.json`:

```json
{
  "id": "hello_world",
  "name": "Hello World",
  "version": "1.0.0",
  "description": "Example voice command",
  "entrypoint": "plugin.py",
  "commands": ["скажи привет"],
  "permissions": []
}
```

Example `plugin.py`:

```python
def handle(command: str) -> str:
    return "Привет, сэр."
```

The `commands` list contains exact phrases routed to the plugin. The
`handle(command)` function must return a text response. Plugins are installed
under the current user's J.A.R.V.I.S data directory and loaded locally; no
internet connection is required. Version 1 does not install dependencies or
support nested package files.

Each package is limited to 2 MB per file and 3 MB total when unpacked. The compressed archive is capped at 4 MB, and installation is limited to five attempts per minute per running J.A.R.V.I.S process. Duplicate
archive entries, duplicate command phrases, and commands already owned by
J.A.R.V.I.S or another installed plugin are rejected. This prevents a plugin
from shadowing built-in commands such as «помощь», «время», or mail/calendar actions.

Account integration hardening rejects unknown provider identifiers, validates
single-recipient email addresses, and caps remote list requests. Windows CI
also runs `pip-audit --strict` to check installed dependencies against known
published vulnerability advisories.
## Anonymous installation counter

The Windows client contains an optional first-launch counter integration. Once the Cloudflare Worker has been deployed, set `JARVIS_INSTALL_COUNTER_URL` to its base URL (or set `DEFAULT_COUNTER_API_URL` in `src/jarvis_pc/install_counter.py`). The client sends a single idempotent event in a background thread; failed requests are retried on a later launch. A random UUIDv4 is stored in the current user's J.A.R.V.I.S settings and only its SHA-256 hash is stored by the API. No hostname, account name, hardware ID, or client IP is sent in the event payload. Until an API URL is configured, the integration remains disabled and does not affect startup.

## Browser control

The first supported browsers are Google Chrome, Yandex Browser, and DuckDuckGo
Browser. J.A.R.V.I.S resolves installed executables through Windows App Paths
registry entries and known per-user/system installation locations. The selected
browser preference is used for navigation and supported window controls.

Voice commands include:

- «открой Chrome», «открой Яндекс», «открой DuckDuckGo»
- «открой сайт example.com» or «открой https://example.com»
- «найди в интернете ...», «поищи в интернете ...», «загугли ...»
- «назад», «вперёд», «обнови страницу»
- «новая вкладка», «закрой вкладку», «следующая вкладка», «предыдущая вкладка»
- «найди на странице ...» — ищет конкретную фразу в открытой странице через встроенный поиск браузера.
- «введи текст ...» — вводит текст в уже сфокусированное поле браузера; команда не нажимает Enter и не отправляет форму.
- «прокрути вниз», «прокрути вверх»
- «в начало страницы», «в конец страницы»

Navigation accepts only HTTP(S) addresses and rejects embedded credentials.
Search terms are URL-encoded and sent to a fixed HTTPS search endpoint.
Window controls use standard keyboard shortcuts and only target a visible
window whose process executable matches the selected supported browser. Windows
must allow J.A.R.V.I.S to activate that window; if activation fails, no shortcut
is sent. The browser must already have a visible window for these controls. Text entry targets
only the currently focused control, does not submit forms, and should not be used
for passwords or other secrets. The user must focus the intended field first.

Microsoft Store/MSIX installations of DuckDuckGo may not expose a conventional
executable path and can therefore be reported as not found. Arbitrary page-element clicking, automatic field discovery, signing in, form
submission, downloads, and media playback/seek are not implemented.

## Design principles

- **Offline-first:** local commands, monitoring, and configured voice processing work without internet.
- **Optional cloud AI:** network-backed reasoning and web features are add-ons, never a dependency for local control.
- **Explicit permissions:** sensitive actions require confirmation; no unrestricted shell execution.
- **Modular architecture:** voice, UI, local actions, system monitoring, and cloud providers remain separate.

## Initial setup

Requirements: Windows 11 and Python 3.11 or newer.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[voice,integrations]"
python -m jarvis_pc
```

## Current limitations

Wake-word detection currently uses Vosk's constrained Russian grammar. Detection
quality depends on the selected Vosk model, microphone, and room acoustics.
Cloud AI and a curated plugin marketplace are not implemented yet. Gmail and Calendar support reading recent inbox messages and upcoming events, sending plain-text email, and creating timed calendar events. Sending and event creation always require explicit confirmation. Ping is measured in the background against Cloudflare DNS (1.1.1.1); it displays OFFLINE when the host cannot be reached.
The installer will be created only after the application has been implemented and tested.


Голосовой ввод подавляет распознавание во время озвучивания ответов J.A.R.V.I.S и ещё 450 мс после окончания речи, чтобы исключить акустическое эхо. Микрофонный поток остаётся открытым.
