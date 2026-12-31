"""Optional offline speech input/output adapters.

Speech input is push-to-talk only. No microphone is opened in standby.
Install the optional voice dependencies and place a Vosk Russian model in
models/vosk-model-small-ru-0.22, or set JARVIS_VOSK_MODEL to its directory.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DEFAULT_MODEL = Path(__file__).resolve().parents[2] / "models" / "vosk-model-small-ru-0.22"


def recognize_once(seconds: int = 5) -> str:
    """Record a short utterance and decode it locally with Vosk."""
    try:
        import sounddevice as sd
        from vosk import KaldiRecognizer, Model
    except ImportError as exc:
        raise RuntimeError(
            'Голосовой ввод не установлен. Выполните: pip install -e ".[voice]"'
        ) from exc

    model_path = Path(os.environ.get("JARVIS_VOSK_MODEL", str(DEFAULT_MODEL)))
    if not model_path.is_dir():
        raise RuntimeError(
            "Не найдена русская модель Vosk. Поместите её в "
            f"{DEFAULT_MODEL} или задайте JARVIS_VOSK_MODEL."
        )

    sample_rate = 16_000
    model = Model(str(model_path))
    recognizer = KaldiRecognizer(model, sample_rate)
    audio = sd.rec(
        int(seconds * sample_rate),
        samplerate=sample_rate,
        channels=1,
        dtype="int16",
    )
    sd.wait()
    recognizer.AcceptWaveform(audio.tobytes())
    result = json.loads(recognizer.FinalResult())
    return str(result.get("text", "")).strip()


class SpeechOutput:
    """Non-blocking local text-to-speech using the installed Windows voice."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def speak(self, text: str) -> None:
        if text:
            threading.Thread(target=self._speak_worker, args=(text,), daemon=True).start()

    def _speak_worker(self, text: str) -> None:
        try:
            import pyttsx3
        except ImportError:
            return
        with self._lock:
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", 175)
                engine.say(text)
                engine.runAndWait()
                engine.stop()
            except Exception:
                return
