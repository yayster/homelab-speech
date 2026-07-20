# homelab-speech

**Local LLM → validate → NATS → TTS → Whisper QC → PA**

Operational speech stack for a homelab: publishers turn metrics into speakable text with a local Ollama model; a consumer service pulls jobs from NATS, synthesizes audio (Coqui XTTS and other engines), quality-checks with Whisper, and plays on a PA.

This repository is a **scrubbed, public** presentation of patterns used in private production trees. Defaults use placeholder hostnames so you can run against your own NATS / Ollama / TTS endpoints.

> **Status:** Phases 1–2 done — `speech/` consumer and `announce/` publisher imported and scrubbed. Examples + GitHub push remaining. See [`docs/PUBLIC_RELEASE_PLAN.md`](docs/PUBLIC_RELEASE_PLAN.md).

## Architecture (generic)

```text
┌─────────────────┐     metrics      ┌──────────────────┐
│  metrics DB /   │ ───────────────► │ announce service │
│  sensors        │                  │  Ollama route    │
└─────────────────┘                  │  validate / TTS  │
                                     │  prep text       │
                                     └────────┬─────────┘
                                              │ NATS speak.command
                                              ▼
                                     ┌──────────────────┐
                                     │ speech service   │
                                     │  TTS engines     │
                                     │  Whisper QC      │
                                     │  aplay / PA      │
                                     └──────────────────┘
```

| Role | Public name | Responsibility |
|------|-------------|----------------|
| LLM primary / fallback | `llm-primary`, `llm-fallback` | Ollama chat / generate |
| TTS API | `tts-host` | Coqui XTTS (or compatible) |
| Message bus | `nats` | `speak.command` subject |
| Speech consumer | `speech-host` | Synthesize, QC, play |
| Announce publisher | `announce-host` | Schedule + publish |

## Layout

| Path | Purpose |
|------|---------|
| [`speech/`](speech/) | NATS consumer, multi-engine TTS, Whisper QC |
| [`announce/`](announce/) | Metrics → LLM → validate → NATS publisher |
| [`examples/`](examples/) | Minimal publish / compose stubs |
| [`docs/`](docs/) | Architecture, protocol, scrub plan |

## Quick start (planned)

```bash
# 1) NATS
docker compose -f examples/docker-compose.yml up -d

# 2) Configure
cp speech/config.example.yaml speech/config.yaml
cp announce/.env.example announce/.env
# edit URLs for your ollama / tts / nats

# 3) Publish a test line
python examples/publish_speak_command.py "Hello from the speech bus"

# 4) Run consumer (on a host with audio + TTS access)
cd speech && pip install -r requirements.txt
python speech_service.py
```

## Portfolio relevance

- Queue-backed service design (NATS), not a notebook demo  
- Primary/fallback LLM routing under load  
- Output validation before speak  
- TTS multi-engine + STT quality loop  
- systemd-oriented deployment examples  

## License

MIT — see [LICENSE](LICENSE).

## Private origins

Production configs, robot stacks, and site-specific data remain in private Forgejo/homelab trees and are **not** mirrored here.
