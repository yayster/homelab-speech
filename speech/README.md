# speech — NATS consumer + TTS + Whisper QC

Consumes messages on a configurable NATS subject (default `speak.command`), synthesizes audio via one or more TTS engines (Coqui XTTS, etc.), optionally runs Whisper-based quality checks / repair, and plays audio on the local PA.

## Configure

```bash
cp config.example.yaml config.yaml
# set nats.url, tts endpoints, engine preference
pip install -r requirements.txt
# optional heavy deps:
# pip install -r requirements-xtts.txt
```

## Run

```bash
python speech_service.py
```

## Status

Modules will be copied and scrubbed from the private `t430-speech` tree per [`docs/PUBLIC_RELEASE_PLAN.md`](../docs/PUBLIC_RELEASE_PLAN.md).
