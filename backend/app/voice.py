import base64
import io
import uuid
import time
from pathlib import Path
from threading import Lock
from typing import Any

import httpx

from .groq_client import GroqClientError


ALLOWED_AUDIO_TYPES = {
    "audio/webm": ".webm",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
}


class VoiceSessionManager:
    def __init__(self):
        self._lock = Lock()
        self._active_session: str | None = None
        self._generation: int | None = None
        self._created_at: float | None = None
        self._session_timeout_seconds = 300

    def create(self) -> str:
        with self._lock:
            if (
                self._active_session
                and self._created_at is not None
                and time.monotonic() - self._created_at < self._session_timeout_seconds
            ):
                raise RuntimeError("A voice session is already active.")
            self._active_session = str(uuid.uuid4())
            self._generation = None
            self._created_at = time.monotonic()
            return self._active_session

    def set_generation(self, session_id: str, generation: int) -> bool:
        with self._lock:
            if self._active_session != session_id:
                return False
            self._generation = generation
            return True

    def generation(self, session_id: str) -> int | None:
        with self._lock:
            return self._generation if self._active_session == session_id else None

    def cancel(self, session_id: str) -> bool:
        with self._lock:
            if self._active_session != session_id:
                return False
            self._active_session = None
            self._generation = None
            self._created_at = None
            return True

    def finish(self, session_id: str) -> None:
        with self._lock:
            if self._active_session == session_id:
                self._active_session = None
                self._generation = None
                self._created_at = None

    def active(self, session_id: str) -> bool:
        with self._lock:
            return self._active_session == session_id


class PlaybackManager:
    def __init__(self):
        self._lock = Lock()
        self._active_playback: str | None = None
        self._generation: int | None = None

    def start(self, generation: int) -> str:
        with self._lock:
            if self._active_playback:
                raise RuntimeError("Audio playback is already active.")
            playback_id = str(uuid.uuid4())
            self._active_playback = playback_id
            self._generation = generation
            return playback_id

    def available(self) -> bool:
        with self._lock:
            return self._active_playback is None

    def finish(self, playback_id: str) -> int | None:
        with self._lock:
            if playback_id != self._active_playback:
                return None
            generation = self._generation
            self._active_playback = None
            self._generation = None
            return generation

    def active(self, playback_id: str) -> bool:
        with self._lock:
            return playback_id == self._active_playback


class VoiceSessionCancelled(Exception):
    """Raised when a user cancels an active voice session."""


def validate_audio(
    content: bytes,
    content_type: str | None,
    filename: str | None,
    max_bytes: int,
) -> str:
    if not content:
        raise ValueError("The recording is empty.")
    if len(content) > max_bytes:
        raise ValueError(f"Audio exceeds the {max_bytes // 1_000_000} MB limit.")
    normalized_type = (content_type or "").split(";", 1)[0].lower()
    filename_extension = Path(filename).suffix.lower() if filename else ""
    extension = ALLOWED_AUDIO_TYPES.get(normalized_type)
    if extension is None and filename_extension in set(ALLOWED_AUDIO_TYPES.values()):
        extension = filename_extension
    if extension is None:
        raise ValueError("Unsupported audio format. Use WebM, WAV, MP3, M4A, or OGG.")
    if filename_extension and filename_extension != extension:
        raise ValueError("Audio MIME type and filename extension do not match.")
    if not _has_audio_signature(content, extension):
        raise ValueError("Audio content does not match a supported format.")
    return extension


def _has_audio_signature(content: bytes, extension: str) -> bool:
    if extension == ".wav":
        return len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WAVE"
    if extension == ".ogg":
        return content.startswith(b"OggS") and len(content) >= 27
    if extension == ".webm":
        return content.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in content[:128].lower()
    if extension == ".m4a":
        brands = (b"M4A ", b"mp42", b"isom", b"iso2")
        return len(content) >= 12 and content[4:8] == b"ftyp" and any(
            brand in content[8:32] for brand in brands
        )
    if extension == ".mp3":
        if content.startswith(b"ID3") and len(content) >= 10:
            return True
        return len(content) >= 2 and content[0] == 0xFF and (content[1] & 0xE0) == 0xE0
    return False


async def transcribe_audio(
    api_key: str,
    model: str,
    content: bytes,
    extension: str,
    language: str,
    timeout: float = 60.0,
) -> str:
    if not api_key.strip():
        raise GroqClientError(
            "Groq is not configured. Add GROQ_API_KEY to backend/.env and restart the backend."
        )
    files = {"file": (f"recording{extension}", io.BytesIO(content), _content_type(extension))}
    data: dict[str, str] = {"model": model}
    if language.strip():
        data["language"] = language.strip()
    headers = {"Authorization": f"Bearer {api_key.strip()}"}
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers=headers,
                data=data,
                files=files,
            )
    except httpx.TimeoutException as exc:
        raise GroqClientError("Speech recognition took too long. Please try again.") from exc
    except httpx.RequestError as exc:
        raise GroqClientError("Unable to reach Groq for speech recognition.") from exc
    if response.status_code in (401, 403):
        raise GroqClientError("Groq rejected the API key. Check GROQ_API_KEY in backend/.env.")
    if response.status_code == 429:
        raise GroqClientError("Groq rate limit reached. Please wait a moment and try again.")
    if response.status_code >= 400:
        raise GroqClientError(f"Speech recognition failed: {_error_detail(response)}")
    try:
        text = response.json().get("text", "")
    except (ValueError, TypeError):
        raise GroqClientError("Speech recognition returned an invalid response.")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("No speech was detected.")
    return text.strip()


async def synthesize_speech(
    text: str,
    voice: str,
    rate: str,
    volume: str,
) -> dict[str, str]:
    if not text.strip():
        raise ValueError("There is no response to speak.")
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError("Install edge-tts to enable voice output.") from exc
    communicate = edge_tts.Communicate(text.strip(), voice, rate=rate, volume=volume)
    output = io.BytesIO()
    try:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                output.write(chunk["data"])
    except Exception as exc:
        raise RuntimeError("Text-to-speech could not generate audio.") from exc
    audio = output.getvalue()
    if not audio:
        raise RuntimeError("Text-to-speech returned no audio.")
    return {
        "audio_base64": base64.b64encode(audio).decode("ascii"),
        "content_type": "audio/mpeg",
    }


def _content_type(extension: str) -> str:
    return next(
        content_type
        for content_type, suffix in ALLOWED_AUDIO_TYPES.items()
        if suffix == extension
    )


def _error_detail(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        message = error.get("message") if isinstance(error, dict) else None
        if isinstance(message, str) and message.strip():
            return message.strip()
    except (ValueError, TypeError):
        pass
    return f"provider returned HTTP {response.status_code}"
