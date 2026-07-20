"""TTS engine backends — Piper, local Coqui XTTS-v2, and remote XTTS API."""

from __future__ import annotations

import json
import logging
import subprocess
import time
import wave
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib import error, parse, request

LOG = logging.getLogger("speech-service")

# Reserved voice tokens that force the clone / default path (not Coqui stock names).
CLONE_VOICE_ALIASES = frozenset(
    {
        "",
        "default",
        "clone",
        "house",
        "reference",
        "local",
    }
)


class TTSEngine(ABC):
    sample_rate: int

    @abstractmethod
    def synthesize(self, text: str, voice: str | None = None) -> bytes:
        """Return 16-bit mono PCM audio bytes.

        voice: optional Coqui stock speaker name (remote XTTS). None / clone aliases
        use the engine default (clone wav or piper).
        """


class PiperEngine(TTSEngine):
    def __init__(self, model_path: str, length_scale: str = "1.25", sample_rate: int = 22050):
        self.model_path = Path(model_path)
        self.piper_bin = Path("piper")
        self.length_scale = length_scale
        self.sample_rate = sample_rate

    def synthesize(self, text: str, voice: str | None = None) -> bytes:
        if voice and voice.strip().lower() not in CLONE_VOICE_ALIASES:
            LOG.warning("Piper ignores voice=%r; using single piper model", voice)
        cmd = [
            str(self.piper_bin),
            "-m",
            str(self.model_path),
            "--output-raw",
            "--length_scale",
            self.length_scale,
        ]
        result = subprocess.run(cmd, input=text.encode(), capture_output=True, check=True)
        return result.stdout


class RemoteXTTSEngine(TTSEngine):
    """Coqui XTTS-v2 remote (GPU).

    - Default / clone: POST multipart /v1/tts_clone with speaker_wav
    - Named clone aliases: same clone path with a different reference WAV
    - Named voice: POST /v1/tts?text=&speaker=&language= (stock Coqui speakers)
    """

    def __init__(
        self,
        *,
        url: str = "http://tts-host:5002/v1/tts_clone",
        speaker_wav: str,
        language: str = "en",
        sample_rate: int = 24000,
        timeout_sec: float = 60.0,
        speakers_url: str | None = None,
        named_tts_url: str | None = None,
        speakers_ttl_sec: float = 3600.0,
        clone_voices: dict[str, str] | None = None,
    ):
        self.clone_url = url.rstrip("/")
        self.api_base = _xtts_api_base(self.clone_url)
        self.named_tts_url = (named_tts_url or f"{self.api_base}/v1/tts").rstrip("/")
        self.speakers_url = (speakers_url or f"{self.api_base}/v1/speakers").rstrip("/")
        self.speaker_wav = str(Path(speaker_wav).expanduser())
        if not Path(self.speaker_wav).is_file():
            raise FileNotFoundError(f"XTTS speaker_wav not found: {self.speaker_wav}")
        # alias (lower) -> absolute path to reference WAV for /v1/tts_clone
        self.clone_voices: dict[str, str] = {}
        for alias, path in (clone_voices or {}).items():
            key = str(alias).strip().lower()
            if not key:
                continue
            resolved = str(Path(path).expanduser())
            if not Path(resolved).is_file():
                LOG.warning("clone_voices %r wav missing: %s (skipped)", alias, resolved)
                continue
            self.clone_voices[key] = resolved
        if self.clone_voices:
            LOG.info(
                "Loaded %d clone voice aliases: %s",
                len(self.clone_voices),
                ", ".join(sorted(self.clone_voices)),
            )
        self.language = language
        self.sample_rate = sample_rate
        self.timeout_sec = timeout_sec
        self.speakers_ttl_sec = speakers_ttl_sec
        self._speakers: set[str] = set()
        self._speakers_by_lower: dict[str, str] = {}
        self._speakers_fetched_at = 0.0

    def refresh_speakers(self, force: bool = False) -> set[str]:
        now = time.monotonic()
        if (
            not force
            and self._speakers
            and (now - self._speakers_fetched_at) < self.speakers_ttl_sec
        ):
            return self._speakers
        try:
            req = request.Request(self.speakers_url, method="GET")
            with request.urlopen(req, timeout=min(15.0, self.timeout_sec)) as resp:
                payload = json.loads(resp.read().decode())
            names = payload.get("speakers") if isinstance(payload, dict) else payload
            if not isinstance(names, list):
                raise ValueError(f"unexpected speakers payload type: {type(names)}")
            self._speakers = {str(n) for n in names if n}
            self._speakers_by_lower = {n.lower(): n for n in self._speakers}
            self._speakers_fetched_at = now
            LOG.info(
                "Loaded %d Coqui stock speakers from %s",
                len(self._speakers),
                self.speakers_url,
            )
        except Exception as exc:
            if self._speakers:
                LOG.warning("Speaker list refresh failed (%s); keeping cached %d", exc, len(self._speakers))
            else:
                LOG.warning("Speaker list fetch failed (%s); named voices unavailable until refresh", exc)
        return self._speakers

    def resolve_clone_alias(self, voice: str | None) -> str | None:
        """Return reference WAV path for a configured clone alias, or None."""
        if voice is None:
            return None
        key = str(voice).strip().lower()
        if not key or key in CLONE_VOICE_ALIASES:
            return None
        return self.clone_voices.get(key)

    def resolve_voice(self, voice: str | None) -> str | None:
        """Return canonical Coqui speaker name, or None for clone/default path."""
        if voice is None:
            return None
        raw = str(voice).strip()
        if not raw or raw.lower() in CLONE_VOICE_ALIASES:
            return None
        # Named clone aliases (anne, …) are not Coqui stock speakers.
        if raw.lower() in self.clone_voices:
            return None
        self.refresh_speakers()
        if not self._speakers_by_lower:
            LOG.warning("No speaker allowlist; refusing voice=%r (using clone)", raw)
            return None
        canonical = self._speakers_by_lower.get(raw.lower())
        if canonical is None:
            LOG.warning("Unknown voice=%r (not in Coqui allowlist); using clone", raw)
            return None
        return canonical

    def synthesize(self, text: str, voice: str | None = None) -> bytes:
        clone_wav = self.resolve_clone_alias(voice)
        if clone_wav is not None:
            LOG.info(
                "TTS path=clone-alias requested_voice=%r speaker_wav=%s",
                voice,
                Path(clone_wav).name,
            )
            return self._synthesize_clone(text, speaker_wav=clone_wav)
        speaker = self.resolve_voice(voice)
        if speaker is None:
            LOG.info("TTS path=clone requested_voice=%r", voice)
            return self._synthesize_clone(text)
        LOG.info("TTS path=named speaker=%r requested_voice=%r", speaker, voice)
        return self._synthesize_named(text, speaker)

    def _synthesize_named(self, text: str, speaker: str) -> bytes:
        params = parse.urlencode(
            {
                "text": text.strip(),
                "speaker": speaker,
                "language": self.language,
            }
        )
        url = f"{self.named_tts_url}?{params}"
        req = request.Request(url, data=b"", method="POST")
        try:
            with request.urlopen(req, timeout=self.timeout_sec) as resp:
                wav_bytes = resp.read()
        except error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:200]
            raise RuntimeError(f"remote XTTS named HTTP {exc.code}: {detail}") from exc
        except error.URLError as exc:
            raise RuntimeError(f"remote XTTS named unreachable at {url}: {exc}") from exc
        return self._wav_bytes_to_pcm(wav_bytes)

    def _synthesize_clone(self, text: str, speaker_wav: str | None = None) -> bytes:
        import uuid

        wav_path = speaker_wav or self.speaker_wav
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        speaker_bytes = Path(wav_path).read_bytes()
        speaker_name = Path(wav_path).name
        body = b"".join(
            [
                _multipart_field(boundary, "text", text.strip()),
                _multipart_field(boundary, "language", self.language),
                _multipart_file(
                    boundary,
                    "speaker_wav",
                    speaker_name,
                    "audio/wav",
                    speaker_bytes,
                ),
                f"--{boundary}--\r\n".encode(),
            ]
        )
        req = request.Request(
            self.clone_url,
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with request.urlopen(req, timeout=self.timeout_sec) as resp:
                wav_bytes = resp.read()
        except error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:200]
            raise RuntimeError(f"remote XTTS HTTP {exc.code}: {detail}") from exc
        except error.URLError as exc:
            raise RuntimeError(f"remote XTTS unreachable at {self.clone_url}: {exc}") from exc

        return self._wav_bytes_to_pcm(wav_bytes)

    def _wav_bytes_to_pcm(self, wav_bytes: bytes) -> bytes:
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)
            wav_path.write_bytes(wav_bytes)
        try:
            return _wav_to_pcm_s16le(wav_path, expected_rate=self.sample_rate)
        finally:
            wav_path.unlink(missing_ok=True)


class LocalXTTSEngine(TTSEngine):
    """Coqui XTTS-v2 — local CPU inference (fallback / dev only)."""

    def __init__(
        self,
        *,
        speaker_wav: str,
        language: str = "en",
        model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2",
        sample_rate: int = 24000,
    ):
        self.speaker_wav = str(Path(speaker_wav).expanduser())
        if not Path(self.speaker_wav).is_file():
            raise FileNotFoundError(f"XTTS speaker_wav not found: {self.speaker_wav}")

        self.language = language
        self.model_name = model_name
        self.sample_rate = sample_rate
        self._tts = None

    def _load(self):
        if self._tts is None:
            from TTS.api import TTS

            self._tts = TTS(self.model_name, gpu=False)
        return self._tts

    def synthesize(self, text: str, voice: str | None = None) -> bytes:
        if voice and voice.strip().lower() not in CLONE_VOICE_ALIASES:
            LOG.warning("Local XTTS clone path ignores stock voice=%r", voice)
        import tempfile

        tts = self._load()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            wav_path = Path(tmp.name)

        try:
            tts.tts_to_file(
                text=text,
                file_path=str(wav_path),
                speaker_wav=self.speaker_wav,
                language=self.language,
            )
            return _wav_to_pcm_s16le(wav_path, expected_rate=self.sample_rate)
        finally:
            wav_path.unlink(missing_ok=True)


def _xtts_api_base(clone_url: str) -> str:
    """http://host:5002/v1/tts_clone -> http://host:5002"""
    u = clone_url.rstrip("/")
    for suffix in ("/v1/tts_clone", "/v1/tts"):
        if u.endswith(suffix):
            return u[: -len(suffix)]
    if u.endswith("/v1"):
        return u[:-3]
    return u


def _wav_to_pcm_s16le(path: Path, expected_rate: int | None = None) -> bytes:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        sample_rate = wav.getframerate()
        frames = wav.readframes(wav.getnframes())

    if sample_width != 2:
        raise ValueError(f"unsupported WAV sample width: {sample_width}")
    if channels == 2:
        frames = _stereo_to_mono(frames, sample_width)
    elif channels != 1:
        raise ValueError(f"unsupported WAV channels: {channels}")

    if expected_rate and sample_rate != expected_rate:
        # XTTS should already be 24 kHz; trust file rate for QC if mismatch.
        pass
    return frames


def _multipart_field(boundary: str, name: str, value: str) -> bytes:
    return (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n"
    ).encode()


def _multipart_file(
    boundary: str,
    name: str,
    filename: str,
    content_type: str,
    payload: bytes,
) -> bytes:
    return (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode() + payload + b"\r\n"


def _stereo_to_mono(frames: bytes, sample_width: int) -> bytes:
    import struct

    count = len(frames) // (sample_width * 2)
    out = []
    for i in range(count):
        left = struct.unpack_from("<h", frames, i * 4)[0]
        right = struct.unpack_from("<h", frames, i * 4 + 2)[0]
        out.append((left + right) // 2)
    return struct.pack(f"<{len(out)}h", *out)


def build_engine(config: dict[str, Any]) -> TTSEngine:
    tts_cfg = config.get("tts", {})
    engine = str(tts_cfg.get("engine", "piper")).lower()

    if engine == "xtts":
        xtts_cfg = tts_cfg.get("xtts", {})
        speaker_wav = xtts_cfg.get(
            "speaker_wav",
            "./voices/reference_speaker.wav",
        )
        language = str(xtts_cfg.get("language", "en"))
        sample_rate = int(xtts_cfg.get("sample_rate", 24000))
        mode = str(xtts_cfg.get("mode", "remote")).lower()
        if mode == "remote":
            raw_clones = xtts_cfg.get("clone_voices") or {}
            clone_voices = (
                {str(k): str(v) for k, v in raw_clones.items()}
                if isinstance(raw_clones, dict)
                else {}
            )
            return RemoteXTTSEngine(
                url=str(
                    xtts_cfg.get("url", "http://tts-host:5002/v1/tts_clone")
                ),
                speaker_wav=speaker_wav,
                language=language,
                sample_rate=sample_rate,
                timeout_sec=float(xtts_cfg.get("timeout_sec", 60)),
                speakers_url=xtts_cfg.get("speakers_url"),
                named_tts_url=xtts_cfg.get("named_tts_url"),
                speakers_ttl_sec=float(xtts_cfg.get("speakers_ttl_sec", 3600)),
                clone_voices=clone_voices,
            )
        return LocalXTTSEngine(
            speaker_wav=speaker_wav,
            language=language,
            model_name=str(
                xtts_cfg.get("model_name", "tts_models/multilingual/multi-dataset/xtts_v2")
            ),
            sample_rate=sample_rate,
        )

    piper_cfg = config.get("piper", tts_cfg.get("piper", {}))
    return PiperEngine(
        model_path=piper_cfg.get(
            "model_path",
            "./models/en_US-lessac-medium.onnx",
        ),
        length_scale=str(piper_cfg.get("length_scale", "1.25")),
        sample_rate=int(piper_cfg.get("sample_rate", 22050)),
    )
