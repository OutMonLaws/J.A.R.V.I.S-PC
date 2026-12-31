# J.A.R.V.I.S-PC

A modular desktop assistant for Windows 11.

## Current features

- Animated desktop core with manual activation and standby modes.
- Offline local command router with an explicit allow-list.
- Live CPU and RAM utilization monitoring.
- Live network upload and download throughput monitoring.
- Timestamped event log.
- Optional offline speech input (Vosk) and speech output (pyttsx3).
- Windows CI checks for Python syntax and automated tests.

## Voice setup (optional)

Install voice dependencies:

```powershell
pip install -e ".[voice]"
```

Download and extract a Vosk Russian model, then place its folder at
`models/vosk-model-small-ru-0.22`. Alternatively, set the `JARVIS_VOSK_MODEL`
environment variable to the model folder.

Voice input is push-to-talk: the microphone opens only after pressing
**ГОЛОСОВАЯ КОМАНДА · 5 СЕК** and closes after the five-second capture.
No speech is streamed to a cloud service. Vosk recognition runs locally;
text-to-speech uses the locally installed voice through pyttsx3.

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
pip install -e .
python -m jarvis_pc
```

## Current limitations

Wake-word activation ("Джарвис"), continuous hands-free listening, ping measurement,
cloud AI, and the plugin manager are not implemented yet. Voice input currently uses
a manual five-second capture, avoiding microphone use in standby. The installer will
be created only after the application has been implemented and tested.
