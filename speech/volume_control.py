"""Software + ALSA volume control with a tiny web UI for the speech service."""

from __future__ import annotations

import json
import logging
import struct
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse


DEFAULT_VOLUME = 0.45  # previous setup was effectively 100% / full-scale PCM
STATE_FILENAME = "volume_state.json"

# HTML UI served at /
_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Speech volume</title>
  <style>
    :root {
      --bg: #0f1419;
      --card: #1a2332;
      --text: #e7ecf3;
      --muted: #8b9bb4;
      --accent: #5b9fd4;
      --ok: #3dcf8e;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0; min-height: 100vh;
      font-family: "Segoe UI", system-ui, sans-serif;
      background: radial-gradient(1200px 600px at 20% -10%, #1c2a40, var(--bg));
      color: var(--text);
      display: flex; align-items: center; justify-content: center;
      padding: 1.5rem;
    }
    .card {
      width: min(440px, 100%);
      background: var(--card);
      border: 1px solid #2a3a52;
      border-radius: 16px;
      padding: 1.75rem 1.5rem 1.5rem;
      box-shadow: 0 18px 50px rgba(0,0,0,.35);
    }
    h1 { margin: 0 0 .25rem; font-size: 1.35rem; font-weight: 600; }
    .sub { color: var(--muted); font-size: .9rem; margin-bottom: 1.4rem; }
    .level {
      font-size: 3rem; font-weight: 700; letter-spacing: -0.03em;
      text-align: center; margin: .5rem 0 1rem;
    }
    .level span { color: var(--accent); }
    input[type=range] {
      width: 100%; accent-color: var(--accent); height: 2rem; cursor: pointer;
    }
    .row {
      display: flex; justify-content: space-between; color: var(--muted);
      font-size: .8rem; margin-top: .25rem;
    }
    .status {
      margin-top: 1.1rem; padding: .75rem .9rem; border-radius: 10px;
      background: #121a26; color: var(--muted); font-size: .85rem;
      min-height: 2.6rem;
    }
    .status.ok { color: var(--ok); }
    .btns { display: flex; gap: .5rem; margin-top: 1rem; flex-wrap: wrap; }
    button {
      flex: 1; min-width: 4.5rem;
      border: 1px solid #2a3a52; background: #121a26; color: var(--text);
      border-radius: 10px; padding: .55rem .4rem; cursor: pointer; font-size: .9rem;
    }
    button:hover { border-color: var(--accent); }
    button.primary { background: #24384f; border-color: var(--accent); }
  </style>
</head>
<body>
  <div class="card">
    <h1>Speech volume</h1>
    <div class="sub">homelab PA · software gain + ALSA mixer</div>
    <div class="level"><span id="pct">—</span>%</div>
    <input id="slider" type="range" min="0" max="100" step="1" value="45" />
    <div class="row"><span>Mute</span><span>Full</span></div>
    <div class="btns">
      <button type="button" data-v="20">20%</button>
      <button type="button" data-v="35">35%</button>
      <button type="button" data-v="50">50%</button>
      <button type="button" data-v="70">70%</button>
      <button type="button" class="primary" id="test">Test</button>
    </div>
    <div class="status" id="status">Loading…</div>
  </div>
  <script>
    const slider = document.getElementById('slider');
    const pct = document.getElementById('pct');
    const status = document.getElementById('status');
    let timer = null;

    function show(msg, ok) {
      status.textContent = msg;
      status.className = 'status' + (ok ? ' ok' : '');
    }
    function paint(v) {
      const p = Math.round(v * 100);
      slider.value = String(p);
      pct.textContent = String(p);
    }
    async function load() {
      try {
        const r = await fetch('/api/volume');
        const j = await r.json();
        paint(j.volume);
        show('Ready · volume ' + Math.round(j.volume * 100) + '%', true);
      } catch (e) {
        show('Failed to load volume: ' + e, false);
      }
    }
    async function setVolume(v, announce) {
      try {
        if (announce) show('Speaking test… (~5–15s after TTS)', false);
        const r = await fetch('/api/volume', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({volume: v, test: !!announce})
        });
        const j = await r.json();
        if (!r.ok) throw new Error(j.error || r.statusText);
        paint(j.volume);
        show(
          (announce
            ? 'Test queued — listen for “Volume is now … percent” · '
            : 'Saved · ') + Math.round(j.volume * 100) + '%',
          true
        );
      } catch (e) {
        show('Set failed: ' + e, false);
      }
    }
    slider.addEventListener('input', () => {
      paint(Number(slider.value) / 100);
      clearTimeout(timer);
      timer = setTimeout(() => setVolume(Number(slider.value) / 100, false), 120);
    });
    document.querySelectorAll('button[data-v]').forEach(btn => {
      btn.addEventListener('click', () => setVolume(Number(btn.dataset.v) / 100, false));
    });
    document.getElementById('test').addEventListener('click', () => {
      setVolume(Number(slider.value) / 100, true);
    });
    load();
  </script>
</body>
</html>
"""


class VolumeControl:
    """Thread-safe playback gain (0..1) with optional ALSA mixer sync + HTTP UI."""

    def __init__(
        self,
        *,
        initial: float = DEFAULT_VOLUME,
        state_path: Optional[Path] = None,
        alsa_card: int = 0,
        alsa_controls: Optional[list[str]] = None,
        apply_alsa: bool = True,
        logger: Optional[logging.Logger] = None,
    ):
        self._lock = threading.RLock()
        self._logger = logger or logging.getLogger("speech-volume")
        self.state_path = Path(state_path) if state_path else None
        self.alsa_card = int(alsa_card)
        self.alsa_controls = list(
            alsa_controls
            or ["Master", "PCM", "Headphone", "Speaker"]
        )
        self.apply_alsa = bool(apply_alsa)
        self._volume = self._clamp(initial)
        if self.state_path:
            loaded = self._load_state()
            if loaded is not None:
                self._volume = loaded
        # Push mixer on boot so hardware matches software gain.
        if self.apply_alsa:
            self._set_alsa(self._volume)

    @staticmethod
    def _clamp(value: float) -> float:
        try:
            v = float(value)
        except (TypeError, ValueError):
            return DEFAULT_VOLUME
        return max(0.0, min(1.0, v))

    @property
    def volume(self) -> float:
        with self._lock:
            return self._volume

    def get(self) -> dict[str, Any]:
        with self._lock:
            return {
                "volume": round(self._volume, 4),
                "percent": int(round(self._volume * 100)),
                "apply_alsa": self.apply_alsa,
                "alsa_controls": list(self.alsa_controls),
                "state_path": str(self.state_path) if self.state_path else None,
            }

    def set(self, value: float) -> dict[str, Any]:
        v = self._clamp(value)
        with self._lock:
            self._volume = v
            if self.state_path:
                self._save_state(v)
            if self.apply_alsa:
                self._set_alsa(v)
            self._logger.info("volume set to %.0f%% (%.3f)", v * 100, v)
            return self.get()

    def scale_pcm(self, pcm: bytes) -> bytes:
        """Apply current gain to mono S16_LE PCM (software volume)."""
        with self._lock:
            gain = self._volume
        if not pcm or gain >= 0.999:
            return pcm
        if gain <= 0.0:
            return b"\x00" * len(pcm)
        n = len(pcm) // 2
        out = bytearray(n * 2)
        for i in range(n):
            sample = struct.unpack_from("<h", pcm, i * 2)[0]
            scaled = int(sample * gain)
            if scaled > 32767:
                scaled = 32767
            elif scaled < -32768:
                scaled = -32768
            struct.pack_into("<h", out, i * 2, scaled)
        return bytes(out)

    def _load_state(self) -> Optional[float]:
        try:
            if not self.state_path or not self.state_path.exists():
                return None
            data = json.loads(self.state_path.read_text())
            if "volume" in data:
                return self._clamp(data["volume"])
        except Exception as exc:
            self._logger.warning("volume state load failed: %s", exc)
        return None

    def _save_state(self, volume: float) -> None:
        try:
            assert self.state_path is not None
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"volume": volume}, indent=2) + "\n")
            tmp.replace(self.state_path)
        except Exception as exc:
            self._logger.warning("volume state save failed: %s", exc)

    def _set_alsa(self, volume: float) -> None:
        """Sync hardware mixer without double-crushing loudness.

        Speech loudness is primarily software gain on PCM. ALSA Master/Headphone
        use a large dB range (e.g. 45% ≈ −36 dB on this chip), so matching the
        UI percent 1:1 made mid settings nearly inaudible after software scaling.

        Policy: mute at 0; otherwise open ALSA fully (100%) and let software
        volume alone set loudness so UI 100% matches the old full-blast level.
        """
        if volume <= 0.001:
            percent = 0
            switch = "mute"
        else:
            percent = 100
            switch = "unmute"
        for control in self.alsa_controls:
            try:
                subprocess.run(
                    [
                        "amixer",
                        "-c",
                        str(self.alsa_card),
                        "-q",
                        "set",
                        control,
                        f"{percent}%",
                        switch,
                    ],
                    check=False,
                    capture_output=True,
                    timeout=3,
                )
            except Exception as exc:
                self._logger.debug("amixer %s failed: %s", control, exc)


class VolumeHTTPServer:
    """Background ThreadingHTTPServer for the volume UI."""

    def __init__(
        self,
        volume: VolumeControl,
        *,
        host: str = "0.0.0.0",
        port: int = 8090,
        on_test: Optional[Any] = None,
        logger: Optional[logging.Logger] = None,
    ):
        self.volume = volume
        self.host = host
        self.port = int(port)
        self.on_test = on_test
        self._logger = logger or logging.getLogger("speech-volume")
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                outer._logger.debug("volume-ui: " + fmt, *args)

            def _send(self, code: int, body: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, payload: dict) -> None:
                data = json.dumps(payload).encode()
                self._send(code, data, "application/json")

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    self._send(200, _UI_HTML.encode(), "text/html; charset=utf-8")
                    return
                if path == "/api/volume":
                    self._json(200, outer.volume.get())
                    return
                if path == "/api/health":
                    self._json(200, {"ok": True, **outer.volume.get()})
                    return
                self._json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if path != "/api/volume":
                    self._json(404, {"error": "not found"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    data = json.loads(raw.decode() or "{}")
                except json.JSONDecodeError:
                    # Also accept form: volume=0.5
                    qs = parse_qs(raw.decode())
                    data = {"volume": qs.get("volume", ["0.45"])[0]}
                try:
                    if "volume" not in data and "percent" in data:
                        data["volume"] = float(data["percent"]) / 100.0
                    result = outer.volume.set(data.get("volume", outer.volume.volume))
                except Exception as exc:
                    self._json(400, {"error": str(exc)})
                    return
                if data.get("test") and outer.on_test:
                    try:
                        outer.on_test(result["volume"])
                    except Exception as exc:
                        outer._logger.warning("volume test speak failed: %s", exc)
                self._json(200, result)

        self._handler_cls = Handler

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._httpd = ThreadingHTTPServer((self.host, self.port), self._handler_cls)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="volume-ui",
            daemon=True,
        )
        self._thread.start()
        self._logger.info(
            "Volume web UI on http://%s:%s/ (software gain + ALSA)",
            self.host if self.host != "0.0.0.0" else "0.0.0.0",
            self.port,
        )

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
