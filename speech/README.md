# speech — NATS consumer + TTS + Whisper QC

Consumes `speak.command` messages, synthesizes audio (Piper or Coqui XTTS), runs Whisper quality checks / repair, and plays on a local PA (`aplay`).

## Layout

| File | Role |
|------|------|
| `speech_service.py` | NATS subscribe, phrase split, QC loop, playback, volume UI |
| `tts_engines.py` | Piper + local/remote XTTS |
| `tts_normalize.py` | Speakability normalization |
| `tts_repair.py` | Progressive repair for solar-style scripts |
| `whisper_qc.py` | Faster-Whisper fidelity scoring |
| `volume_control.py` | Software + ALSA volume + optional web UI |
| `address_speech.py` | Site-name cleanup (fictional “River House” demos) |
| `config.example.yaml` | Copy to `config.yaml` (gitignored) |

## Setup

```bash
cd speech
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml
# edit nats host, tts-host URL, paths to models/voices
mkdir -p logs voices models
```

Place optional assets (not in git):

- `voices/reference_speaker.wav` — clone default  
- `models/en_US-lessac-medium.onnx` — Piper model  

Remote XTTS: point `tts.xtts.url` at your GPU host (`http://tts-host:5002/v1/tts_clone`).

## Run

```bash
# terminal 1 — bus
docker compose -f ../examples/docker-compose.yml up -d

# terminal 2 — consumer
python speech_service.py --config config.yaml

# terminal 3 — publish
python test_speak.py "Hello from the speech bus."
```

## Tests (no NATS / no audio required)

```bash
python -m unittest test_qc_repair.py -v
```

## Voices

See [`docs/speak-voices.md`](docs/speak-voices.md).

## Ops

- Example unit: `../systemd/speech.service.example`  
- Volume UI: `http://0.0.0.0:8090/` when enabled in config  
- Transcripts: `logs/pa-spoken.jsonl`  
