"""Anonymous, idempotent first-launch reporting for the public install counter."""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
import uuid

from PySide6.QtCore import QSettings

# Set this after the Cloudflare Worker has been deployed. Environment variable
# override is useful for local testing and does not require changing source.
DEFAULT_COUNTER_API_URL = "https://jarvis-install-counter.outmonlaws-jarvis.workers.dev"


def _counter_url() -> str:
    return os.environ.get("JARVIS_INSTALL_COUNTER_URL", DEFAULT_COUNTER_API_URL).strip().rstrip("/")


def record_first_launch() -> None:
    """Send one anonymous event per local installation without blocking startup."""
    base_url = _counter_url()
    if not base_url:
        return

    settings = QSettings("OutMonLaws", "JARVIS-PC")
    install_id = str(settings.value("install_counter/install_id", "") or "")
    try:
        uuid.UUID(install_id)
    except (ValueError, TypeError, AttributeError):
        install_id = str(uuid.uuid4())
        settings.setValue("install_counter/install_id", install_id)
        settings.sync()

    if settings.value("install_counter/accepted", False, type=bool):
        return

    def send() -> None:
        payload = json.dumps({"install_id": install_id}).encode("utf-8")
        request = urllib.request.Request(
            f"{base_url}/install",
            data=payload,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                if response.status == 200:
                    accepted_settings = QSettings("OutMonLaws", "JARVIS-PC")
                    accepted_settings.setValue("install_counter/accepted", True)
                    accepted_settings.sync()
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            # Retry on a later launch with the same UUID. The API is idempotent.
            return

    threading.Thread(target=send, name="jarvis-install-counter", daemon=True).start()
