# J.A.R.V.I.S-PC

A modular desktop voice assistant for Windows 11.

## Design principles

- **Offline-first:** local commands and core desktop features work without an internet connection.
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

The first milestone is a launchable desktop shell. Voice recognition, wake-word detection, system monitoring, and cloud providers will be added as isolated modules.
