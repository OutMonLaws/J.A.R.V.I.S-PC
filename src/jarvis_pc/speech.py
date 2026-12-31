"""Continuous offline wake-word and command recognition using Vosk.

The audio stream stays open while the listener is enabled. In standby the
recognizer is constrained to the wake phrase only; after "Джарвис" it
temporarily switches to full Russian command recognition.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Iterator

DEFAULT_MODEL = Path(__file__).resolve().parents[2] / "models" / "vosk-model-small-ru-0.22"
SAMPLE_RATE = 16_000
BLOCK_SIZE = 4_000
WAKE_GRAMMAR = json.dumps(["джарвис", "[unk]"], ensure_ascii=False)
RECONNECT_DELAY = 3.0


def audio_error_message(exc: Exception) -> str:
    """Return a useful, non-technical microphone diagnostic."""
    detail = str(exc).strip()
    lowered = detail.lower()
    if "device" in lowered and ("invalid" in lowered or "not found" in lowered):
        return "Микрофон не найден. Подключите устройство и проверьте его в настройках звука Windows."
    if "busy" in lowered or "unanticipated host error" in lowered:
        return "Микрофон занят другим приложением или аудиодрайвером."
    if "permission" in lowered or "access" in lowered:
        return "Нет доступа к микрофону. Разрешите приложениям доступ к микрофону в настройках Windows."
    return f"Ошибка микрофона: {detail or exc.__class__.__name__}"


def listen_continuously(
    stop_event: threading.Event,
    speaking_event: threading.Event | None = None,
) -> Iterator[tuple[str, str]]:
    """Yield voice events while suppressing J.A.R.V.I.S's own TTS playback."""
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
    while not stop_event.is_set():
        wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
        command_recognizer = None
        awaiting_command = False
        suppress_until = 0.0
        was_speaking = False
        try:
            with sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                blocksize=BLOCK_SIZE,
                dtype="int16",
                channels=1,
            ) as stream:
                while not stop_event.is_set():
                    data, overflowed = stream.read(BLOCK_SIZE)
                    if overflowed:
                        # A dropped block is safer to ignore than to feed corrupted audio.
                        continue

                    speaking = speaking_event is not None and speaking_event.is_set()
                    if speaking:
                        was_speaking = True
                        awaiting_command = False
                        command_recognizer = None
                        wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
                        continue
                    if was_speaking:
                        was_speaking = False
                        suppress_until = time.monotonic() + 0.45
                        wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
                        continue
                    if time.monotonic() < suppress_until:
                        continue

                    if not awaiting_command:
                        partial = json.loads(wake_recognizer.PartialResult()).get(
                            "partial", ""
                        ).lower()
                        complete = wake_recognizer.AcceptWaveform(data)
                        heard = ""
                        if complete:
                            heard = json.loads(wake_recognizer.Result()).get(
                                "text", ""
                            ).lower()
                        if "джарвис" in partial or "джарвис" in heard:
                            awaiting_command = True
                            command_recognizer = KaldiRecognizer(model, SAMPLE_RATE)
                            yield ("wake", "Слушаю команду.")
                        continue

                    if command_recognizer is not None and command_recognizer.AcceptWaveform(data):
                        command = str(
                            json.loads(command_recognizer.Result()).get("text", "")
                        ).strip()
                        if command:
                            yield ("command", command)
                        else:
                            yield ("empty", "Команда не распознана.")
                        awaiting_command = False
                        command_recognizer = None
                        wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
        except Exception as exc:
            if stop_event.is_set():
                break
            yield ("audio_error", audio_error_message(exc))
            # Reopen the device after a short pause; do not terminate voice control.
            if stop_event.wait(RECONNECT_DELAY):
                break


class SpeechOutput:
    """Non-blocking local text-to-speech using the installed Windows voice."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.speaking_event = threading.Event()

    def speak(self, text: str) -> None:
        if text:
            threading.Thread(target=self._speak_worker, args=(text,), daemon=True).start()

    def _speak_worker(self, text: str) -> None:
        try:
            import pyttsx3
        except ImportError:
            return
        with self._lock:
            self.speaking_event.set()
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", 175)
                engine.say(text)
                engine.runAndWait()
                engine.stop()
            except Exception:
                return
            finally:
                self.speaking_event.clear()
