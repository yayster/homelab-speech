# announce — metrics → LLM → NATS

Scheduled (or on-demand) publisher: read metrics, ask a local Ollama model for a natural-language line, validate speakability, normalize for TTS, publish to NATS for the speech consumer.

## Configure

```bash
cp .env.example .env
pip install -r requirements.txt
```

## Run

```bash
python -m announce_service
```

## Status

Package will be imported and scrubbed from private `announce-service` per the public release plan. Hardware-specific solar/inverter details are stubbed or removed for the public tree.
