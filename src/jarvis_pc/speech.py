"""Continuous offline wake-word and command recognition using Vosk.

The audio stream stays open while the listener is enabled. In standby the
recognizer is constrained to the wake phrase only; after "Джарвис" it
temporarily switches to full Russian command recognition.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Iterator

DEFAULT_MODEL = Path(__file__).resolve().parents[2] / "models" / "vosk-model-small-ru-0.22"
SAMPLE_RATE = 16_000
WAKE_GRAMMAR = json.dumps(["джарвис", "[unk]"], ensure_ascii=False)


def listen_continuously(stop_event: threading.Event) -> Iterator[tuple[str, str]]:
    """Yield wake/command/error events while keeping one microphone stream open."""
    try:
        import sounddevice as sd
        from vosk import KaldiRecognizer, Model
    except ImportError as exc:
        raise RuntimeError(
            'Голосовой модуль не установлен. Выполните: pip install -e ".[voice]"'
        ) from exc

    model_path = Path(os.environ.get("JARVIS_VOSK_MODEL", str(DEFAULT_MODEL)))
    if not model_path.is_dir():
        raise RuntimeError(
            "Не найдена русская модель Vosk. Поместите её в "
            f"{DEFAULT_MODEL} или задайте JARVIS_VOSK_MODEL."
        )

    model = Model(str(model_path))
    wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
    command_recognizer = None
    awaiting_command = False

    with sd.RawInputStream(
        samplerate=SAMPLE_RATE,
        blocksize=4000,
        dtype="int16",
        channels=1,
    ) as stream:
        while not stop_event.is_set():
            data, overflowed = stream.read(4000)
            if overflowed:
                continue

            if not awaiting_command:
                partial = json.loads(wake_recognizer.PartialResult()).get("partial", "").lower()
                complete = wake_recognizer.AcceptWaveform(data)
                heard = ""
                if complete:
                    heard = json.loads(wake_recognizer.Result()).get("text", "").lower()
                if "джарвис" in partial or "джарвис" in heard:
                    awaiting_command = True
                    command_recognizer = KaldiRecognizer(model, SAMPLE_RATE)
                    yield ("wake", "Слушаю команду.")
                continue

            if command_recognizer is not None and command_recognizer.AcceptWaveform(data):
                command = str(json.loads(command_recognizer.Result()).get("text", "")).strip()
                if command:
                    yield ("command", command)
                else:
                    yield ("empty", "Команда не распознана.")
                awaiting_command = False
                command_recognizer = None
                wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)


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
