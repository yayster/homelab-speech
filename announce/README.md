# announce — metrics → LLM → NATS

Publisher that turns solar (and optional weather) metrics into a short spoken line:

1. Read latest snapshot from Postgres  
2. Route Ollama **primary → fallback** if the primary host is busy  
3. Prompt + validate speakability  
4. Publish JSON to NATS `speak.command` for the [`speech/`](../speech/) consumer  

Public tree uses fictional **River House** site voice and placeholder hostnames.

## Layout

| Path | Role |
|------|------|
| `announce_service/` | Python package |
| `config.py` | Env-based settings |
| `ollama_route.py` | Primary/fallback probe |
| `prompt.py` / `llm_validate.py` | Generation + validation |
| `speech.py` | NATS publish |
| `announcer.py` | Orchestration |
| `schema.sql` | `announce_log` / state tables |
| `.env.example` | Copy to `.env` |

## Setup

```bash
cd announce
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# set POSTGRES_* and OLLAMA_* for your lab
psql "$DATABASE_URL" -f schema.sql   # or apply schema.sql on metrics DB
```

## Run

```bash
python -m announce_service
```

Health: `http://0.0.0.0:8081/health` (default).

## Tests

```bash
cd announce
pip install pytest
POSTGRES_PASSWORD=test pytest announce_service/test_*.py -q
```

Pure unit tests mock Ollama probes and do not need a live GPU.

## systemd

See `systemd/announce.service.example`.
