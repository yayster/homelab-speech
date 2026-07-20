#!/usr/bin/env python3
"""
Speech Service - NATS to TTS (Piper or Coqui XTTS-v2) with normalize + Whisper QC.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import re
import signal
import struct
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

STALE_SPEAK_AT_SEC = 30

# Hard cap for a single TTS request. Prefer packing well under this so XTTS has
# less room to invent mid-utterance junk (see fidelity QC / multi-sentence glitches).
MAX_CHARS_PER_SYNTH = 220
PREFERRED_CHARS_PER_SYNTH = 100


def split_for_tts(
    text: str,
    max_chars: int = MAX_CHARS_PER_SYNTH,
    preferred_chars: int = PREFERRED_CHARS_PER_SYNTH,
) -> list[str]:
    """Split into speakable chunks without breaking mid-sentence when possible.

    Packs sentence-ish units up to ``preferred_chars`` (hard ceiling ``max_chars``)
    so multi-clause agent lines are not forced into one long XTTS pass.
    """
    text = " ".join(text.split()).strip()
    if not text:
        return []
    pack_limit = max(40, min(preferred_chars, max_chars))
    if len(text) <= pack_limit:
        return [text]

    # Sentence-ish split, then pack up to pack_limit (never above max_chars).
    parts = re.split(r'(?<=[.!?])\s+', text)
    chunks: list[str] = []
    buf = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if not buf:
            candidate = part
        else:
            candidate = f"{buf} {part}"
        limit = max_chars if len(part) > pack_limit else pack_limit
        if len(candidate) <= limit and len(candidate) <= max_chars:
            # Prefer not packing a second sentence once we already have one full
            # sentence in the buffer and the candidate would exceed pack_limit.
            if buf and len(candidate) > pack_limit:
                chunks.append(buf)
                buf = part
            else:
                buf = candidate
            continue
        if buf:
            chunks.append(buf)
        if len(part) <= max_chars:
            buf = part
        else:
            # Hard-wrap very long sentences on word boundaries.
            words = part.split()
            buf = ""
            for w in words:
                trial = w if not buf else f"{buf} {w}"
                if len(trial) <= max_chars:
                    buf = trial
                else:
                    if buf:
                        chunks.append(buf)
                    buf = w
    if buf:
        chunks.append(buf)
    return chunks



try:
    import nats
    from nats.aio.client import Client as NATSClient
except ImportError:
    print("ERROR: nats-py not installed. Run: pip install nats-py")
    sys.exit(1)

from tts_engines import TTSEngine, build_engine
from tts_normalize import normalize_for_tts
from tts_repair import is_speakable, repair_for_attempt
from volume_control import DEFAULT_VOLUME, VolumeControl, VolumeHTTPServer
from whisper_qc import QCResult, WhisperQC


DEFAULT_CONFIG = {
    "nats": {
        "host": "127.0.0.1",
        "port": 4222,
        "subject": "speak.command",
    },
    "tts": {
        "engine": "piper",
        "piper": {
            "model_path": "./models/en_US-lessac-medium.onnx",
            "sample_rate": 22050,
            "length_scale": "1.25",
        },
        "xtts": {
            "mode": "remote",
            "url": "http://tts-host:5002/v1/tts_clone",
            "speaker_wav": "./voices/reference_speaker.wav",
            "language": "en",
            "sample_rate": 24000,
            "timeout_sec": 60,
        },
    },
    "piper": {
        "model_path": "./models/en_US-lessac-medium.onnx",
        "sample_rate": 22050,
        "length_scale": "1.25",
    },
    "audio": {
        "device": "plughw:0,0",
        # Amp/speaker wake: pure digital silence often never opens the gate.
        # Play a near-ultrasonic tone (inaudible to most adults) so the hardware
        # sees real energy before speech. Needs sample_rate > 2*freq (48 kHz / 20 kHz).
        "warmup_sec": 1.0,
        "warmup_mode": "tone",  # "tone" | "silence"
        "warmup_freq_hz": 20000,
        "warmup_sample_rate": 48000,
        "warmup_amplitude": 0.4,
        # Back-compat alias for warmup_sec
        "warmup_silence_sec": 1.0,
        # Playback gain 0.0–1.0 (was effectively 1.0 / ALSA 100% before this).
        "volume": 0.45,
        "apply_alsa_volume": True,
        "alsa_card": 0,
        "alsa_controls": ["Master", "PCM", "Headphone", "Speaker"],
        "volume_state_file": "volume_state.json",
        "web_ui": {
            "enabled": True,
            "host": "0.0.0.0",
            "port": 8090,
        },
    },
    "service": {
        "log_file": "./logs/speech-service.log",
        "spoken_transcript_file": "./logs/pa-spoken.jsonl",
    },
    "qc": {
        "enabled": True,
        "model": "tiny.en",
        "max_attempts": 5,
        "min_score": 0.72,
        "min_coverage": 0.55,
        "min_content_recall": 0.72,
        "min_content_precision": 0.78,
        "max_extra_content_words": 2,
    },
}


def load_config(config_path: Optional[str] = None) -> dict:
    config = DEFAULT_CONFIG.copy()
    if config_path and Path(config_path).exists():
        try:
            import yaml

            with open(config_path) as handle:
                user_cfg = yaml.safe_load(handle) or {}
            for section, values in user_cfg.items():
                if isinstance(values, dict):
                    config.setdefault(section, {}).update(values)
                else:
                    config[section] = values
        except Exception as exc:
            print(f"Warning: Could not load config: {exc}")
    return config


def setup_logging(log_file: str) -> logging.Logger:
    logger = logging.getLogger("speech-service")
    logger.setLevel(logging.INFO)

    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    handler = logging.FileHandler(log_file)
    handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s"))
    logger.addHandler(handler)

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(console)

    return logger


def parse_speak_at(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _engine_label(config: dict, engine: TTSEngine) -> str:
    tts_cfg = config.get("tts", {})
    engine_name = str(tts_cfg.get("engine", "piper")).lower()
    if engine_name == "xtts":
        xtts_cfg = tts_cfg.get("xtts", {})
        mode = str(xtts_cfg.get("mode", "remote")).lower()
        if mode == "remote":
            return f"xtts-remote@{xtts_cfg.get('url', 'http://tts-host:5002/v1/tts_clone')}"
        return "xtts-local"
    return engine_name


def _stop_process(proc: subprocess.Popen, logger: Optional[logging.Logger] = None) -> None:
    """Stop only our aplay child — never pkill -x aplay (that chops other utterances)."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1.0)
    except Exception as exc:
        if logger:
            logger.warning("failed stopping aplay child pid=%s: %s", proc.pid, exc)


class AudioPlayer:
    def __init__(
        self,
        device: str = "plughw:0,0",
        sample_rate: int = 22050,
        warmup_sec: float = 1.0,
        warmup_mode: str = "tone",
        warmup_freq_hz: float = 20000.0,
        warmup_sample_rate: int = 48000,
        warmup_amplitude: float = 0.4,
        volume: Optional[VolumeControl] = None,
    ):
        self.device = device
        self.sample_rate = sample_rate
        self.warmup_sec = max(0.0, float(warmup_sec))
        self.warmup_mode = str(warmup_mode or "tone").strip().lower()
        self.warmup_freq_hz = float(warmup_freq_hz)
        self.warmup_sample_rate = int(warmup_sample_rate)
        self.warmup_amplitude = max(0.0, min(1.0, float(warmup_amplitude)))
        self.volume = volume

    def silence_pcm(self, duration_sec: float, sample_rate: Optional[int] = None) -> bytes:
        """Return mono S16_LE zero samples for the given duration."""
        if duration_sec <= 0:
            return b""
        rate = int(sample_rate or self.sample_rate)
        n_samples = int(rate * duration_sec)
        return b"\x00\x00" * n_samples

    def effective_warmup_freq(self, sample_rate: Optional[int] = None) -> float:
        rate = int(sample_rate or self.warmup_sample_rate)
        max_freq = rate * 0.49
        freq = float(self.warmup_freq_hz)
        if freq <= 0 or freq >= max_freq:
            return max_freq * 0.95
        return freq

    def tone_pcm(
        self,
        duration_sec: float,
        *,
        freq_hz: Optional[float] = None,
        sample_rate: Optional[int] = None,
        amplitude: Optional[float] = None,
    ) -> bytes:
        """Mono S16_LE sine tone (short fades to avoid clicks)."""
        if duration_sec <= 0:
            return b""
        rate = int(sample_rate or self.warmup_sample_rate)
        freq = float(freq_hz if freq_hz is not None else self.effective_warmup_freq(rate))
        amp_f = float(amplitude if amplitude is not None else self.warmup_amplitude)
        amp_f = max(0.0, min(1.0, amp_f))
        max_freq = rate * 0.49
        if freq <= 0 or freq >= max_freq:
            freq = max_freq * 0.95
        n_samples = int(rate * duration_sec)
        if n_samples <= 0:
            return b""
        peak = int(32767 * amp_f)
        fade = min(n_samples // 4, max(1, int(rate * 0.005)))  # ~5 ms edges
        out = bytearray(n_samples * 2)
        two_pi_f_over_r = 2.0 * math.pi * freq / rate
        for i in range(n_samples):
            if i < fade:
                env = i / fade
            elif i >= n_samples - fade:
                env = (n_samples - i) / fade
            else:
                env = 1.0
            sample = int(peak * env * math.sin(two_pi_f_over_r * i))
            if sample > 32767:
                sample = 32767
            elif sample < -32768:
                sample = -32768
            struct.pack_into("<h", out, i * 2, sample)
        return bytes(out)

    @staticmethod
    def resample_pcm_s16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
        """Linear-resample mono S16_LE PCM to a new sample rate."""
        if not pcm or src_rate == dst_rate:
            return pcm
        if src_rate <= 0 or dst_rate <= 0:
            raise ValueError("sample rates must be positive")
        n_src = len(pcm) // 2
        if n_src == 0:
            return b""
        n_dst = max(1, int(round(n_src * dst_rate / src_rate)))
        out = bytearray(n_dst * 2)
        # Integer arithmetic path for exact 2× (24 kHz → 48 kHz).
        if dst_rate == src_rate * 2:
            for i in range(n_src):
                sample = struct.unpack_from("<h", pcm, i * 2)[0]
                struct.pack_into("<h", out, i * 4, sample)
                struct.pack_into("<h", out, i * 4 + 2, sample)
            return bytes(out)

        for i in range(n_dst):
            src_pos = i * src_rate / dst_rate
            i0 = int(src_pos)
            if i0 >= n_src - 1:
                sample = struct.unpack_from("<h", pcm, (n_src - 1) * 2)[0]
            else:
                frac = src_pos - i0
                s0 = struct.unpack_from("<h", pcm, i0 * 2)[0]
                s1 = struct.unpack_from("<h", pcm, (i0 + 1) * 2)[0]
                sample = int(s0 * (1.0 - frac) + s1 * frac)
            if sample > 32767:
                sample = 32767
            elif sample < -32768:
                sample = -32768
            struct.pack_into("<h", out, i * 2, sample)
        return bytes(out)

    def _playback_timeout(self, audio_data: bytes, sample_rate: int) -> float:
        # 16-bit mono PCM; Piper length_scale ~1.25 needs headroom.
        duration_sec = len(audio_data) / (sample_rate * 2)
        return max(90.0, duration_sec * 2.0 + 20.0)

    def _aplay(
        self,
        audio_data: bytes,
        sample_rate: int,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        if not audio_data:
            return
        cmd = [
            "aplay",
            "-D",
            self.device,
            "-f",
            "S16_LE",
            "-r",
            str(sample_rate),
        ]
        timeout = self._playback_timeout(audio_data, sample_rate)
        last_error = ""

        for attempt in range(3):
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                _stdout, stderr_b = proc.communicate(input=audio_data, timeout=timeout)
            except subprocess.TimeoutExpired:
                _stop_process(proc, logger)
                last_error = f"aplay timed out after {timeout:.0f}s"
                if attempt == 0:
                    continue
                raise RuntimeError(last_error)

            stderr = (stderr_b or b"").decode(errors="replace").strip()
            if proc.returncode == 0:
                return

            last_error = stderr or f"aplay exit {proc.returncode}"
            if attempt < 2:
                if logger:
                    logger.warning(
                        "aplay failed rc=%s attempt=%s: %s",
                        proc.returncode,
                        attempt,
                        last_error[:200],
                    )
                # Device busy is often transient (PipeWire/Pulse). Wait; do not pkill others.
                time.sleep(0.6)
                continue
            raise RuntimeError(f"aplay failed: {last_error}")

        raise RuntimeError(f"aplay failed after retry: {last_error}")

    def play(
        self,
        audio_data: bytes,
        logger: Optional[logging.Logger] = None,
        *,
        warmup: bool = False,
    ) -> None:
        """Play raw S16_LE mono PCM.

        When warmup=True, lead with amp-wake energy in the **same** aplay stream
        so we do not open the device twice (reopen races cause 'device busy').
        Tone mode upsamples speech to the warmup rate so 20 kHz is representable.
        """
        # Software volume on speech only — warmup tone stays full configured amp
        # so a quiet PA still wakes the amp.
        speech_pcm = self.volume.scale_pcm(audio_data) if self.volume else audio_data

        if not warmup or self.warmup_sec <= 0:
            self._aplay(speech_pcm, self.sample_rate, logger)
            return

        if self.warmup_mode == "silence":
            lead = self.silence_pcm(self.warmup_sec, sample_rate=self.sample_rate)
            if logger:
                logger.info(
                    "speaker warmup: %.2fs digital silence @ %d Hz (same stream)",
                    self.warmup_sec,
                    self.sample_rate,
                )
            self._aplay(lead + speech_pcm, self.sample_rate, logger)
            return

        # Near-ultrasonic lead + speech at one sample rate / one aplay.
        rate = self.warmup_sample_rate
        freq = self.effective_warmup_freq(rate)
        lead = self.tone_pcm(
            self.warmup_sec,
            freq_hz=freq,
            sample_rate=rate,
            amplitude=self.warmup_amplitude,
        )
        speech = self.resample_pcm_s16(speech_pcm, self.sample_rate, rate)
        vol_pct = int(round((self.volume.volume if self.volume else 1.0) * 100))
        if logger:
            logger.info(
                "speaker warmup: %.2fs tone %.0f Hz @ %d Hz sr amp=%.2f then speech "
                "(single stream, near-ultrasonic, volume=%d%%)",
                self.warmup_sec,
                freq,
                rate,
                self.warmup_amplitude,
                vol_pct,
            )
        self._aplay(lead + speech, rate, logger)


class SpeechService:
    def __init__(self, config: dict):
        self.config = config
        self.logger = setup_logging(config["service"]["log_file"])
        self.tts = build_engine(config)
        engine_name = config.get("tts", {}).get("engine", "piper")
        audio_cfg = config.get("audio", {})
        warmup_sec = audio_cfg.get("warmup_sec", audio_cfg.get("warmup_silence_sec", 1.0))
        state_name = str(audio_cfg.get("volume_state_file", "volume_state.json"))
        state_path = Path(state_name)
        if not state_path.is_absolute():
            state_path = Path(__file__).resolve().parent / state_path
        self.volume = VolumeControl(
            initial=float(audio_cfg.get("volume", DEFAULT_VOLUME)),
            state_path=state_path,
            alsa_card=int(audio_cfg.get("alsa_card", 0)),
            alsa_controls=list(
                audio_cfg.get(
                    "alsa_controls",
                    ["Master", "PCM", "Headphone", "Speaker"],
                )
            ),
            apply_alsa=bool(audio_cfg.get("apply_alsa_volume", True)),
            logger=self.logger,
        )
        self.player = AudioPlayer(
            audio_cfg.get("device", "plughw:0,0"),
            sample_rate=self.tts.sample_rate,
            warmup_sec=float(warmup_sec),
            warmup_mode=str(audio_cfg.get("warmup_mode", "tone")),
            warmup_freq_hz=float(audio_cfg.get("warmup_freq_hz", 20000)),
            warmup_sample_rate=int(audio_cfg.get("warmup_sample_rate", 48000)),
            warmup_amplitude=float(audio_cfg.get("warmup_amplitude", 0.4)),
            volume=self.volume,
        )
        self._volume_ui: Optional[VolumeHTTPServer] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.logger.info(
            "Playback volume=%.0f%% (software%s)",
            self.volume.volume * 100,
            " + ALSA" if self.volume.apply_alsa else "",
        )
        qc_cfg = config.get("qc", {})
        self.qc = WhisperQC(
            enabled=bool(qc_cfg.get("enabled", True)),
            model_size=str(qc_cfg.get("model", "tiny.en")),
            sample_rate=self.tts.sample_rate,
            min_score=float(qc_cfg.get("min_score", 0.72)),
            min_coverage=float(qc_cfg.get("min_coverage", 0.55)),
            min_content_recall=float(qc_cfg.get("min_content_recall", 0.72)),
            min_content_precision=float(qc_cfg.get("min_content_precision", 0.78)),
            max_extra_content_words=int(qc_cfg.get("max_extra_content_words", 2)),
        )
        # XTTS is non-deterministic: a few re-rolls catch mid-utterance glitches.
        default_attempts = 3 if engine_name == "xtts" else 5
        self.max_qc_attempts = max(1, int(qc_cfg.get("max_attempts", default_attempts)))
        self.nc: Optional[NATSClient] = None
        self._speech_lock = asyncio.Lock()  # synth + QC + play: one utterance at a time
        self._active_jobs: dict[str, asyncio.Task] = {}
        engine_label = _engine_label(config, self.tts)
        self.logger.info("TTS engine=%s sample_rate=%s", engine_label, self.tts.sample_rate)

    def _synthesize_manual(
        self, original: str, voice: str | None = None
    ) -> tuple[bytes, str, bool, QCResult]:
        """Ad-hoc speech (agents, tests) — no solar repair, but real QC + re-synth retries."""
        candidate = normalize_for_tts(original)
        self.logger.info(
            "Manual speech (%d chars, fidelity QC, voice=%r): %s",
            len(candidate),
            voice,
            candidate[:140],
        )
        if not self.qc.enabled:
            audio = self.tts.synthesize(candidate, voice=voice)
            return audio, candidate, True, QCResult(ok=True, heard=candidate, issues=(), score=1.0)

        best_audio: bytes | None = None
        best_result: QCResult | None = None

        for attempt in range(self.max_qc_attempts):
            audio = self.tts.synthesize(candidate, voice=voice)
            result = self.qc.evaluate(candidate, audio)

            if result.ok:
                self.logger.info(
                    "Manual speech Whisper QC ok attempt=%s/%s score=%.2f heard: %s",
                    attempt + 1,
                    self.max_qc_attempts,
                    result.score,
                    result.heard[:140],
                )
                return audio, candidate, True, result

            self.logger.warning(
                "Manual speech Whisper QC fail attempt=%s/%s score=%.2f issues=%s heard: %s",
                attempt + 1,
                self.max_qc_attempts,
                result.score,
                list(result.issues),
                result.heard[:140],
            )
            if best_result is None or result.score > best_result.score:
                best_audio = audio
                best_result = result

        assert best_audio is not None and best_result is not None
        self.logger.warning(
            "Manual speech Whisper QC using best attempt score=%.2f issues=%s",
            best_result.score,
            list(best_result.issues),
        )
        return best_audio, candidate, False, best_result

    def _synthesize_and_qc(
        self, original: str, voice: str | None = None
    ) -> tuple[bytes, str, bool, QCResult]:
        normalized = normalize_for_tts(original)
        if not is_speakable(normalized):
            return self._synthesize_manual(original, voice=voice)

        best_audio: bytes | None = None
        best_text = original
        best_result: QCResult | None = None
        seen_texts: set[str] = set()

        for attempt in range(self.max_qc_attempts):
            candidate = repair_for_attempt(original, attempt)
            if candidate in seen_texts or not is_speakable(candidate):
                if not is_speakable(candidate):
                    self.logger.warning(
                        "QC attempt %s skipped unspeakable repair (%d chars): %s",
                        attempt + 1,
                        len(candidate),
                        candidate[:80],
                    )
                continue
            seen_texts.add(candidate)

            self.logger.info(
                "QC attempt %s/%s (%d chars): %s",
                attempt + 1,
                self.max_qc_attempts,
                len(candidate),
                candidate[:140],
            )
            audio = self.tts.synthesize(candidate, voice=voice)
            result = self.qc.evaluate(candidate, audio)

            if result.ok:
                self.logger.info(
                    "Whisper QC ok attempt=%s score=%.2f heard: %s",
                    attempt + 1,
                    result.score,
                    result.heard[:140],
                )
                return audio, candidate, True, result

            self.logger.warning(
                "Whisper QC attempt %s score=%.2f issues=%s heard: %s",
                attempt + 1,
                result.score,
                list(result.issues),
                result.heard[:140],
            )

            if best_result is None or result.score > best_result.score:
                best_audio = audio
                best_text = candidate
                best_result = result

        if best_audio is None or best_result is None:
            raise RuntimeError("no speakable QC candidates")
        self.logger.warning(
            "Whisper QC using best attempt score=%.2f issues=%s text: %s",
            best_result.score,
            list(best_result.issues),
            best_text[:140],
        )
        return best_audio, best_text, False, best_result

    async def _wait_until_speak_at(self, speak_at: datetime | None) -> float:
        if speak_at is None:
            return 0.0
        now = datetime.now(timezone.utc)
        delay = (speak_at - now).total_seconds()
        if delay > 0:
            self.logger.info(
                "holding playback for %.1fs until speak_at=%s",
                delay,
                speak_at.isoformat(),
            )
            await asyncio.sleep(delay)
            return delay
        if delay < -STALE_SPEAK_AT_SEC:
            self.logger.warning(
                "speak_at %s is %.1fs late; playing immediately",
                speak_at.isoformat(),
                -delay,
            )
        return delay

    def _cancel_superseded_job(self, job_key: str) -> None:
        prior = self._active_jobs.pop(job_key, None)
        if prior and not prior.done():
            prior.cancel()
            self.logger.info("cancelled superseded speech job key=%s", job_key)

    def _render_phrases(
        self, original: str, voice: str | None
    ) -> tuple[list[tuple[bytes, str, bool, QCResult]], str]:
        """Synth all phrases for one message with a single voice (may block)."""
        phrases = split_for_tts(original)
        rendered: list[tuple[bytes, str, bool, QCResult]] = []
        for idx, phrase in enumerate(phrases, start=1):
            if len(phrases) > 1:
                self.logger.info(
                    "Phrase %s/%s (%d chars) voice=%r: %s",
                    idx,
                    len(phrases),
                    len(phrase),
                    voice,
                    phrase[:100],
                )
            audio, spoken, qc_ok, qc_result = self._synthesize_and_qc(phrase, voice=voice)
            rendered.append((audio, spoken, qc_ok, qc_result))
        joined = " ".join(s for _a, s, _ok, _r in rendered)
        return rendered, joined

    async def _play_rendered(
        self, rendered: list[tuple[bytes, str, bool, QCResult]]
    ) -> None:
        """Play all phrases; prepend speaker-warmup silence only on the first."""
        for idx, (audio, _spoken, _ok, _r) in enumerate(rendered):
            await asyncio.to_thread(
                self.player.play,
                audio,
                self.logger,
                warmup=(idx == 0),
            )

    async def _process_speech(
        self,
        original: str,
        speak_at: datetime | None,
        job_key: str,
        *,
        voice: str | None = None,
        source: str | None = None,
    ) -> None:
        prep_started = time.monotonic()
        try:
            if original != normalize_for_tts(original):
                self.logger.info("Incoming text will be normalized/repaired during QC loop")

            if speak_at is not None:
                self.logger.info(
                    "Scheduled speech (speak_at=%s source=%r voice=%r): %s",
                    speak_at.isoformat(),
                    source,
                    voice,
                    original[:140],
                )
            else:
                self.logger.info(
                    "Speaking now (source=%r voice=%r): %s",
                    source,
                    voice,
                    original[:140],
                )

            # IMPORTANT: do NOT hold the speech lock across speak_at waits.
            # Solar prep used to block the bus for ~2 minutes and reorder voices.
            if speak_at is not None:
                # Early prep under lock, release, wait, then lock again only to play.
                async with self._speech_lock:
                    rendered, spoken_text = await asyncio.to_thread(
                        self._render_phrases, original, voice
                    )
                    prep_elapsed = time.monotonic() - prep_started
                    self.logger.info(
                        "TTS+QC prep finished in %.1fs (%d phrase(s))",
                        prep_elapsed,
                        len(rendered),
                    )
                await self._wait_until_speak_at(speak_at)
                async with self._speech_lock:
                    await self._play_rendered(rendered)
            else:
                # Immediate: one lock covers all phrases so multi-part messages
                # cannot be interleaved with solar/clone or another agent.
                async with self._speech_lock:
                    rendered, spoken_text = await asyncio.to_thread(
                        self._render_phrases, original, voice
                    )
                    prep_elapsed = time.monotonic() - prep_started
                    self.logger.info(
                        "TTS+QC prep finished in %.1fs (%d phrase(s))",
                        prep_elapsed,
                        len(rendered),
                    )
                    await self._play_rendered(rendered)

            worst_ok = all(ok for _a, _s, ok, _r in rendered)
            worst_score = min((r.score for _a, _s, _ok, r in rendered), default=1.0)
            status = (
                "completed"
                if worst_ok
                else f"completed (qc warning score={worst_score:.2f})"
            )
            # Full text (not truncated) — this is what Grafana/Loki use for the PA history.
            self.logger.info(
                "PA_SPOKEN status=%s source=%s voice=%s phrases=%d text=%s",
                status,
                source or "unknown",
                voice or "house",
                len(rendered),
                spoken_text,
            )
            self.logger.info(
                "Speech %s | voice=%r source=%r phrases=%d | spoken: %s",
                status,
                voice,
                source,
                len(rendered),
                spoken_text[:140],
            )
            self._append_spoken_transcript(
                text=spoken_text,
                source=source,
                voice=voice,
                phrases=len(rendered),
                status=status,
                qc_score=worst_score,
            )
        except asyncio.CancelledError:
            self.logger.info("speech job cancelled key=%s", job_key)
            raise
        except Exception as exc:
            self.logger.error("Speech error: %s", exc)
        finally:
            self._active_jobs.pop(job_key, None)

    def _append_spoken_transcript(
        self,
        *,
        text: str,
        source: str | None,
        voice: str | None,
        phrases: int,
        status: str,
        qc_score: float,
    ) -> None:
        """Append one line of PA history for humans/Grafana (JSONL)."""
        path = Path(
            self.config.get("service", {}).get(
                "spoken_transcript_file",
                "./logs/pa-spoken.jsonl",
            )
        )
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "source": source or "unknown",
                "voice": voice or "house",
                "phrases": phrases,
                "status": status,
                "qc_score": round(float(qc_score), 3),
                "text": text,
            }
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as exc:
            self.logger.warning("failed writing spoken transcript: %s", exc)

    async def speak_handler(self, msg) -> None:
        try:
            data = json.loads(msg.data.decode())
            original = data.get("text", "").strip()
            if not original:
                return

            speak_at = parse_speak_at(data.get("speak_at"))
            voice_raw = data.get("voice")
            voice = str(voice_raw).strip() if voice_raw is not None else None
            if voice == "":
                voice = None
            source_raw = data.get("source")
            source = str(source_raw).strip() if source_raw is not None else None
            if source == "":
                source = None

            # Visible immediately when anything hits the NATS bus (before TTS).
            self.logger.info(
                "PA_QUEUED source=%s voice=%s speak_at=%s chars=%d text=%s",
                source or "unknown",
                voice or "house",
                speak_at.isoformat() if speak_at else "now",
                len(original),
                original,
            )

            job_key = speak_at.isoformat() if speak_at is not None else f"immediate-{time.time_ns()}"
            self._cancel_superseded_job(job_key)
            task = asyncio.create_task(
                self._process_speech(
                    original,
                    speak_at,
                    job_key,
                    voice=voice,
                    source=source,
                )
            )
            self._active_jobs[job_key] = task
        except Exception as exc:
            self.logger.error("Speech handler error: %s", exc)

    def _start_volume_ui(self) -> None:
        audio_cfg = self.config.get("audio", {})
        ui_cfg = audio_cfg.get("web_ui") or {}
        if not bool(ui_cfg.get("enabled", True)):
            self.logger.info("Volume web UI disabled")
            return

        def on_test(volume: float) -> None:
            pct = int(round(volume * 100))
            text = f"Volume is now {pct} percent."
            job_key = f"volume-test-{time.time_ns()}"
            loop = self._loop
            if loop is None or not loop.is_running():
                self.logger.warning("volume test: event loop not ready")
                return

            def _schedule() -> None:
                task = loop.create_task(
                    self._process_speech(
                        text,
                        None,
                        job_key,
                        voice="Ana Florence",
                        source="volume-ui",
                    )
                )
                self._active_jobs[job_key] = task

            loop.call_soon_threadsafe(_schedule)

        try:
            self._volume_ui = VolumeHTTPServer(
                self.volume,
                host=str(ui_cfg.get("host", "0.0.0.0")),
                port=int(ui_cfg.get("port", 8090)),
                on_test=on_test,
                logger=self.logger,
            )
            self._volume_ui.start()
        except Exception as exc:
            self.logger.error("Volume web UI failed to start: %s", exc)
            self._volume_ui = None

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        engine_label = _engine_label(self.config, self.tts)
        self.logger.info(
            "Starting Speech Service (engine=%s, speak_at prep + Whisper QC)",
            engine_label,
        )
        self._start_volume_ui()
        # Prefetch Coqui stock speaker allowlist when using remote XTTS.
        refresh = getattr(self.tts, "refresh_speakers", None)
        if callable(refresh):
            try:
                speakers = await asyncio.to_thread(refresh, True)
                self.logger.info("Voice allowlist ready (%d Coqui speakers)", len(speakers or []))
            except Exception as exc:
                self.logger.warning("Voice allowlist prefetch failed: %s", exc)

        nats_url = f"nats://{self.config['nats']['host']}:{self.config['nats']['port']}"
        self.nc = await nats.connect(nats_url)
        await self.nc.subscribe(self.config["nats"]["subject"], cb=self.speak_handler)
        self.logger.info("Subscribed to %s", self.config["nats"]["subject"])

        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass
        finally:
            if self._volume_ui:
                self._volume_ui.stop()
            if self.nc:
                await self.nc.close()

    async def shutdown(self) -> None:
        if self._volume_ui:
            self._volume_ui.stop()
        if self.nc:
            await self.nc.close()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=str, help="Path to config file")
    args = parser.parse_args()

    config = load_config(args.config)
    service = SpeechService(config)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(service.shutdown()))

    await service.run()


if __name__ == "__main__":
    asyncio.run(main())