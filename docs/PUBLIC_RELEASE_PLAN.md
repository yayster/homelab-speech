# Public release plan: `homelab-speech`

**Goal:** A clean GitHub portfolio repo that shows production-minded **local LLM + NATS + TTS + Whisper QC** and **scheduled announce pipelines**, without exposing home LAN identity or core robot IP.

**Canonical private sources (do not mirror raw):**

| Source | Role |
|--------|------|
| `~/announce-service/` (esp. `t430-speech/`) | Current production speech consumer + solar announce publisher |
| Forgejo `t430/t430` | Historical t430 scripts/docs (many one-offs; cherry-pick only) |
| Forgejo `picar/*` | **Out of scope** for this repo |

**Target public names:**

- GitHub: `yayster/homelab-speech` (or `davidkayal/homelab-speech`)
- Optional Forgejo mirror later: `yayster/homelab-speech` (public)

---

## 1. Target repository layout

```text
homelab-speech/
├── README.md                 # Architecture, demo, portfolio pitch
├── LICENSE                   # MIT recommended
├── .gitignore
├── .env.example              # Root placeholders only
├── docs/
│   ├── ARCHITECTURE.md       # Generic host roles (no real IPs)
│   ├── NATS_SPEAK_PROTOCOL.md
│   ├── PUBLIC_RELEASE_PLAN.md  # this file (can stay or drop before push)
│   └── SCRUB_CHECKLIST.md
├── speech/                   # PA / TTS consumer (from t430-speech)
│   ├── README.md
│   ├── requirements.txt
│   ├── requirements-xtts.txt
│   ├── speech_service.py
│   ├── tts_engines.py
│   ├── tts_normalize.py
│   ├── tts_repair.py
│   ├── whisper_qc.py
│   ├── volume_control.py
│   ├── config.example.yaml
│   ├── test_*.py
│   └── scripts/
│       ├── install-xtts.sh
│       └── switch-tts-engine.sh
├── announce/                 # Publisher: metrics → LLM → validate → NATS
│   ├── README.md
│   ├── requirements.txt
│   ├── schema.sql            # sanitized
│   ├── .env.example
│   ├── announce_service/     # scrubbed package
│   │   ├── __main__.py
│   │   ├── config.py
│   │   ├── ollama.py
│   │   ├── ollama_route.py
│   │   ├── llm_validate.py
│   │   ├── prompt.py
│   │   ├── speech.py         # NATS publish
│   │   ├── tts.py
│   │   ├── scheduler.py
│   │   ├── site_voice.py     # generic place names only
│   │   ├── fallback.py
│   │   └── test_*.py
│   └── systemd/
│       └── announce.service.example
├── examples/
│   ├── publish_speak_command.py
│   ├── docker-compose.yml    # nats + optional ollama stubs
│   └── sample_speak_payloads.json
└── systemd/
    └── speech.service.example
```

**Out of v1 public tree:**

- Full Forgejo `t430/t430` script landfill (piper experiments, vision one-offs, `*.backup`)
- `picar/*`, Paperclip, accounting
- Real `config.yaml` / `.env` with secrets
- Voice clone WAV assets (unless clearly licensed)
- `docs/STATUS.md` with live deploy IPs
- Female voice demos tied to real people without consent notes

---

## 2. What to include (by value for FDE / Nous)

### Tier A — must ship (core story)

| Component | Source | Why |
|-----------|--------|-----|
| NATS `speak.command` consumer | `t430-speech/speech_service.py` | Queue-driven ops |
| Multi-engine TTS (XTTS + others) | `tts_engines.py` | Production TTS routing |
| Whisper QC + repair loop | `whisper_qc.py`, `tts_repair.py` | Agent-adjacent QC |
| Normalize for speakability | `tts_normalize.py` | Real-world TTS hygiene |
| Ollama primary/fallback routing | `ollama_route.py` | Infra resilience |
| LLM validate pipeline | `llm_validate.py`, `prompt.py`, `fallback.py` | Guardrails |
| NATS publish path | `announce_service/speech.py` | End-to-end bus |
| Protocol doc + examples | new | Recruiters can run mentally |

### Tier B — nice for depth

| Component | Notes |
|-----------|--------|
| Scheduler / prep vs deliver | Shows operational design |
| Health + metrics endpoints | Production habits |
| systemd unit **examples** | Deploy literacy |
| Unit tests that don’t need LAN | CI-friendly |

### Tier C — skip or rewrite

| Item | Why |
|------|-----|
| `site_voice.py` real address catalog | PII / home identity |
| `inverters.py` + serials | Site-specific hardware |
| Solar ECU / weather station pollers | Separate repos later if scrubbed |
| Forgejo t430 vision/piper pile | Noise; not the story |
| CHANGELOG with hostnames | Rewrite high-level only |

---

## 3. Scrub checklist (must pass before first push)

### Identity & location

- [ ] No street address, city+street, or “546 …”
- [ ] No real person full names in voice/docs unless intentional & OK
- [ ] Site voice uses **fictional** place names (`River House`, `North Deck`, …)

### Network & infra

- [ ] No `192.168.x.x`, `10.x.x.x`, Tailscale `100.x` in code/docs
- [ ] Defaults: `nats://nats:4222`, `http://ollama:11434`, `http://tts:5002`
- [ ] Host roles renamed generically:

  | Private | Public docs |
  |---------| | ------------ |
  | abzu | `llm-primary` |
  | zerotwo | `llm-fallback` / `tts-host` |
  | t430 | `speech-host` |
  | enki CT 128 | `announce-host` |
  | db-enki | `metrics-db` |

- [ ] No `*.yayster.com` internal CT hostnames in README
- [ ] No Forgejo LAN URLs (`192.168.4.81:3000`, etc.)

### Secrets & config

- [ ] No real `POSTGRES_PASSWORD`, API keys, tokens
- [ ] `.env.example` / `config.example.yaml` only; real configs gitignored
- [ ] No inverter serials (`RETIRED_INVERTER_SERIALS=…`)
- [ ] No SSH keys, `authorized_keys`, deploy host paths like `/home/hermes/…`

### Media & binary

- [ ] No voice-clone reference WAVs unless license documented
- [ ] No `test_image.jpg` from private cameras
- [ ] No large model weights

### Legal / employer

- [ ] No Microsoft / Scout / Copilot internal workflows
- [ ] No customer data

### Verification commands (run before push)

```bash
# From repo root — should print nothing sensitive
rg -n '192\.168\.|10\.\d+\.|100\.\d+\.|546 |Mangels|yayster\.com|password\s*=\s*[^c]|BEGIN (RSA |OPENSSH )' \
  --glob '!**/.git/**' || true

rg -n 'tailscale|RETIRED_INVERTER|POSTGRES_PASSWORD=[^c]' --glob '!**/.git/**' || true
```

---

## 4. Copy & scrub workflow

### Phase 0 — scaffold (done in this workspace)

- [x] `~/homelab-speech/` layout + this plan  
- [ ] LICENSE, root README, `.gitignore`  
- [ ] Empty modules / example env files  

### Phase 1 — import speech consumer

```bash
# concept only — scrub while copying
rsync -a ~/announce-service/t430-speech/ ~/homelab-speech/speech/ \
  --exclude='.pytest_cache' --exclude='__pycache__' --exclude='config.yaml'
# then: rename config.yaml → config.example.yaml and sanitize
```

Manual edits:

- Defaults in `speech_service.py` / config: generic NATS URL, subjects
- Docs: `docs/speak-voices.md` → generic voice IDs only

### Phase 2 — import announce publisher

```bash
rsync -a ~/announce-service/announce_service/ ~/homelab-speech/announce/announce_service/ \
  --exclude='__pycache__'
# sanitize site_voice.py, inverters.py (stub or remove), .env.example, README
```

Prefer **stubbing** `inverters.py` to a fake metrics provider so the demo runs without solar hardware.

### Phase 3 — cherry-pick from Forgejo `t430/t430` (optional)

Only if still unique after Phase 1–2:

- A single clear “three TTS engines” test idea → merge into `speech/tests/`
- Architecture ideas from `docs/SERVICE_ARCHITECTURE.md` → rewrite into `docs/ARCHITECTURE.md` with no LAN

Do **not** bulk-import `scripts/`.

### Phase 4 — examples that run offline

- `examples/publish_speak_command.py` publishes one JSON message  
- `examples/docker-compose.yml`: `nats:2.10` only (LLM/TTS optional)  
- README “Minimal demo” section  

### Phase 5 — push

```bash
cd ~/homelab-speech
# final scrub scan
gh repo create yayster/homelab-speech --public --source=. --remote=origin --push
# or: create empty on GitHub then git remote add && git push -u origin main
```

Link from GitHub profile README + resume (optional line under Yayster).

---

## 5. README pitch (portfolio wording)

Suggested framing (for recruiters / Nous FDE):

> Homelab speech bus: services publish speak requests on **NATS**; a consumer synthesizes speech (**Coqui XTTS** and other engines), runs **Whisper** quality checks, and plays on a PA. A companion **announce** pipeline turns metrics into validated natural language via **local Ollama** (primary/fallback routing) before enqueueing. Designed for long-running operational use, not a one-shot notebook.

Avoid: real home automation brand dump, robot car IP, Microsoft internal tools.

---

## 6. Relationship to private Forgejo

| Repo | After public release |
|------|----------------------|
| `t430/t430` | Stay on Forgejo; optional note “superseded by homelab-speech for public” |
| `announce-service` on disk / CT 128 | Remains private production tree |
| `homelab-speech` | Public GitHub; optional public Forgejo clone for dual hosting |

**Do not** make production `/opt/announce-service` the public git remote.

---

## 7. Success criteria

- [ ] Stranger can understand architecture in 2 minutes from README  
- [ ] Scrub scan clean  
- [ ] At least one path: “publish NATS message → documented consumer behavior”  
- [ ] Tests for pure functions (normalize, validate) run without LAN  
- [ ] Resume can point to the repo for NATS / XTTS / Whisper / Ollama routing  

---

## 8. Implementation order (next sessions)

1. Finish scaffold README + LICENSE + gitignore + SCRUB_CHECKLIST  
2. Copy+scrub `speech/`  
3. Copy+scrub `announce/` (stub hardware-specific bits)  
4. Examples + architecture doc  
5. Scrub scan + first GitHub push  
6. Profile / resume one-liner  

Estimated effort: **half day** careful scrub, or **1–2 evenings** if rewriting docs carefully.
