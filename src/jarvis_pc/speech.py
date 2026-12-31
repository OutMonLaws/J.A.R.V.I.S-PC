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


def _listen_with_aec(model, stop_event: threading.Event) -> Iterator[tuple[str, str]]:
    """Capture synchronized speaker reference + microphone and feed cleaned PCM to Vosk."""
    import queue
    from vosk import KaldiRecognizer
    from echoff import AecCapture, AecConfig

    frames: queue.Queue = queue.Queue(maxsize=25)

    def enqueue_frame(frame) -> None:
        # Never block Echoff's real-time pairing thread on a slow recognizer.
        try:
            frames.put_nowait(frame)
        except queue.Full:
            try:
                frames.get_nowait()
            except queue.Empty:
                pass
            try:
                frames.put_nowait(frame)
            except queue.Full:
                pass

    while not stop_event.is_set():
        while not frames.empty():
            try:
                frames.get_nowait()
            except queue.Empty:
                break
        capture = AecCapture(
            AecConfig(stream_delay_ms=50, noise_suppression=True),
            on_frame=enqueue_frame,
            console_diagnostics=False,
        )
        try:
            capture.start()
            yield ("aec_starting", "WebRTC AEC запущен. Проверяю синхронизацию аудиопотоков.")
            wake_recognizer = None
            command_recognizer = None
            awaiting_command = False
            command_deadline = 0.0
            readiness_reported = False
            while not stop_event.is_set():
                capture.raise_if_failed()
                try:
                    frame = frames.get(timeout=0.1)
                except queue.Empty:
                    continue
                if not frame.microphone_present:
                    continue
                state = getattr(frame, "state", None)
                if state is not None and state.echo_path_ready and not readiness_reported:
                    readiness_reported = True
                    suppression = state.echo_suppression_db
                    detail = (
                        f" Подавление эха: {suppression:.1f} дБ."
                        if suppression is not None else ""
                    )
                    yield ("aec_ready", "AEC подтвердил готовность эхоканала." + detail)
                audio = _float_samples_to_pcm16(frame.microphone_clean)
                if not awaiting_command:
                    if wake_recognizer is None:
                        wake_recognizer = KaldiRecognizer(model, 48_000, WAKE_GRAMMAR)
                    partial = json.loads(wake_recognizer.PartialResult()).get(
                        "partial", ""
                    ).lower()
                    complete = wake_recognizer.AcceptWaveform(audio)
                    heard = ""
                    if complete:
                        heard = json.loads(wake_recognizer.Result()).get(
                            "text", ""
                        ).lower()
                    if "джарвис" in partial or "джарвис" in heard:
                        awaiting_command = True
                        command_deadline = time.monotonic() + COMMAND_TIMEOUT
                        command_recognizer = KaldiRecognizer(model, 48_000)
                        yield ("wake", "Слушаю команду.")
                    continue

                if command_recognizer is not None:
                    partial_command = json.loads(
                        command_recognizer.PartialResult()
                    ).get("partial", "").strip()
                    if partial_command:
                        command_deadline = time.monotonic() + COMMAND_TIMEOUT
                    if command_deadline_expired(command_deadline):
                        awaiting_command = False
                        command_deadline = 0.0
                        command_recognizer = None
                        wake_recognizer = KaldiRecognizer(model, 48_000, WAKE_GRAMMAR)
                        yield ("timeout", "Время ожидания команды истекло.")
                        continue
                    if command_recognizer.AcceptWaveform(audio):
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
                        wake_recognizer = KaldiRecognizer(model, 48_000, WAKE_GRAMMAR)
        except Exception as exc:
            if stop_event.is_set():
                break
            yield ("audio_error", f"AEC/микрофон: {audio_error_message(exc)}")
            if stop_event.wait(RECONNECT_DELAY):
                break
        finally:
            try:
                capture.stop()
            except Exception:
                pass


def listen_continuously(
    stop_event: threading.Event,
    speaking_event: threading.Event | None = None,
) -> Iterator[tuple[str, str]]:
    """Yield voice events, preferring WebRTC AEC and falling back to TTS gating."""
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
    try:
        import echoff  # noqa: F401
    except ImportError:
        # Keep basic wake-word recognition available if the optional AEC extra
        # was not installed. This path suppresses recognition during TTS.
        pass
    else:
        yield from _listen_with_aec(model, stop_event)
        return

    while not stop_event.is_set():
        wake_recognizer = KaldiRecognizer(model, SAMPLE_RATE, WAKE_GRAMMAR)
        command_recognizer = None
        awaiting_command = False
        command_deadline = 0.0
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
