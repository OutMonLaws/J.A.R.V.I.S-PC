"""Continuous offline wake-word and command recognition using Vosk.

The audio stream stays open while the listener is enabled. In standby the
recognizer is constrained to the wake phrase only; after "Джарвис" it
temporarily switches to full Russian command recognition.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

def _default_model_path() -> Path:
    """Resolve the model beside a PyInstaller onedir executable or source tree."""
    if getattr(sys, "frozen", False):
        candidates = [
            Path(sys.executable).resolve().parent / "models" / "vosk-model-small-ru-0.22",
            Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
            / "models" / "vosk-model-small-ru-0.22",
        ]
    else:
        candidates = [
            Path(__file__).resolve().parents[2] / "models" / "vosk-model-small-ru-0.22"
        ]
    return next((item for item in candidates if item.is_dir()), candidates[0])


DEFAULT_MODEL = _default_model_path()
SAMPLE_RATE = 16_000
BLOCK_SIZE = 4_000
WAKE_GRAMMAR = json.dumps(["джарвис", "[unk]"], ensure_ascii=False)
RECONNECT_DELAY = 3.0
COMMAND_TIMEOUT = 12.0


def command_deadline_expired(deadline: float, now: float | None = None) -> bool:
    """Return whether the wake-word command window has expired."""
    return deadline > 0.0 and (time.monotonic() if now is None else now) >= deadline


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


def _float_samples_to_pcm16(samples: tuple[float, ...]) -> bytes:
    """Convert normalized float PCM to little-endian signed 16-bit PCM."""
    from array import array
    import sys

    pcm = array("h", (
        max(-32768, min(32767, round(float(sample) * 32767)))
        for sample in samples
    ))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()


def listen_continuously(
    stop_event: threading.Event,
    speaking_event: threading.Event | None = None,
    device_name: str = "",
) -> Iterator[tuple[str, str]]:
    """Yield offline voice events using an available Windows input device."""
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
        command_deadline = 0.0
        suppress_until = 0.0
        was_speaking = False
        try:
            devices = sd.query_devices()
            device_index = None
            if device_name:
                device_index = next(
                    (index for index, device in enumerate(devices)
                     if device.get("name") == device_name
                     and device.get("max_input_channels", 0) > 0),
                    None,
                )
                if device_index is None:
                    raise RuntimeError(
                        f"Выбранный микрофон «{device_name}» не найден. "
                        "Откройте настройки микрофона и выберите устройство заново."
                    )
            else:
                default_input = sd.default.device[0]
                candidates = []
                if default_input is not None and int(default_input) >= 0:
                    candidates.append(int(default_input))
                candidates.extend(
                    index for index, device in enumerate(devices)
                    if device.get("max_input_channels", 0) > 0 and index not in candidates
                )
                device_index = next(
                    (index for index in candidates
                     if devices[index].get("max_input_channels", 0) > 0),
                    None,
                )
            if device_index is None:
                raise RuntimeError(
                    "Windows не обнаружила ни одного устройства ввода. "
                    "Подключите микрофон и проверьте разрешения конфиденциальности."
                )
            with sd.RawInputStream(
                device=device_index,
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
                            command_deadline = time.monotonic() + COMMAND_TIMEOUT
                            command_recognizer = KaldiRecognizer(model, SAMPLE_RATE)
                            yield ("wake", "Слушаю команду.")
                        continue

                    if command_recognizer is not None:
                        partial_command = json.loads(
                            command_recognizer.PartialResult()
                        ).get("partial", "").strip()
                        if partial_command:
                            command_deadline = time.monotonic() + COMMAND_TIMEOUT
                        if time.monotonic() >= command_deadline:
                            awaiting_command = False
                            command_deadline = 0.0
                            command_recognizer = None
                            wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
                            yield ("timeout", "Время ожидания команды истекло.")
                            continue
                        if command_recognizer.AcceptWaveform(data):
                            command = str(
                                json.loads(command_recognizer.Result()).get("text", "")
                            ).strip()
                            if command:
                                yield ("command", command)
                            else:
                                yield ("empty", "Команда не распознана.")
                            awaiting_command = False
                            command_deadline = 0.0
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
