# J.A.R.V.I.S-PC

A modular desktop voice assistant for Windows 11.

## Current features

- Animated desktop core with manual activation and standby modes.
- Offline local command router with an explicit allow-list.
- Live CPU and RAM utilization monitoring.
- Live network upload and download throughput monitoring.
- Timestamped event log.
- Windows CI checks for Python syntax and automated tests.

## Design principles

- **Offline-first:** local commands and system monitoring work without an internet connection.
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

Voice activation, speech recognition, speech synthesis, ping measurement, cloud AI, and the plugin manager are not implemented yet. The installer will be created only after the application has been implemented and tested.
