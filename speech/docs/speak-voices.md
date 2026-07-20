# Speak workflow — Coqui voices

**Audience:** humans and agents that publish to NATS `speak.command`  
**Stack:** speech service → Coqui XTTS-v2 (remote or local) → PA speakers  

---

## Why named voices matter

By default, announcements use the **clone path** (a local reference WAV — the “house” voice). That is fine for ambient solar/house lines. For **agent SITREPs** and role-specific alerts, set a **stable named Coqui stock speaker** so the room learns who is talking.

---

## Bus and payload

| Item | Value |
|------|--------|
| NATS | `nats://127.0.0.1:4222` (or your bus) |
| Subject | `speak.command` |
| Consumer | this `speech/` package |

### JSON fields

```json
{
  "text": "SITREP ready. Summary is on screen.",
  "voice": "Nova Hogarth",
  "source": "agent-sitrep"
}
```

| Field | Required | Meaning |
|-------|----------|---------|
| **`text`** | **yes** | Spoken words. Long text is split into phrases under one voice lock. |
| **`voice`** | no | Coqui **stock speaker name**, or a **clone alias** from config. Omit → house clone. |
| **`source`** | no | Free label for logs (`announce`, `agent`, …). |
| **`speak_at`** | no | ISO-8601 UTC for delayed play. Omit for ASAP. |

### Path selection

1. Missing / empty / `default` / `clone` / `house` / `reference` / `local` → **`POST /v1/tts_clone`** with `reference_speaker.wav`.  
2. `voice` matches **`tts.xtts.clone_voices`** alias → clone with that WAV.  
3. `voice` matches **`GET {tts}/v1/speakers`** (case-insensitive) → named stock speaker.  
4. Unknown → house clone + warning log.  

**QC does not switch voices.** Retries keep the same `voice`.

### Clone aliases (optional)

Map in `config.yaml` → `tts.xtts.clone_voices` to local reference WAVs under `voices/` (not committed). Example:

```yaml
clone_voices:
  clone_b: "./voices/clone_b.wav"
```

---

## Suggested role voices (examples)

Pick once and stick to it. Stock names come from the XTTS speakers list.

| Role | Example `voice` |
|------|-----------------|
| Infra / general assistant | `Ana Florence` |
| Ops / executive tone | `Craig Gutsy` |
| Technical lead | `Damien Black` |
| Product / marketing | `Lidiya Szekeres` |
| Design | `Rosemary Okafor` |
| Incident SITREP | `Nova Hogarth` |
| SITREP alternate | `Zofija Kendrick` |
| House / solar PA | *(omit `voice`)* → clone |

List speakers:

```bash
curl -sS http://tts-host:5002/v1/speakers | jq -r '.speakers[]'
```

---

## Publish examples

```bash
# With NATS up (see examples/docker-compose.yml)
python test_speak.py "Hello from the speech bus." --voice "Ana Florence"
python ../examples/publish_speak_command.py "Quarterly check complete."
```

```python
import asyncio, json, nats

async def main():
    nc = await nats.connect("nats://127.0.0.1:4222")
    await nc.publish(
        "speak.command",
        json.dumps({
            "text": "Ready for review.",
            "voice": "Ana Florence",
            "source": "demo",
        }).encode(),
    )
    await nc.drain()

asyncio.run(main())
```

---

## Ops notes

| Item | Hint |
|------|------|
| Service | `speech.service` (see `systemd/speech.service.example`) |
| Volume UI | optional HTTP on port 8090 |
| Logs | `./logs/speech-service.log`, `./logs/pa-spoken.jsonl` |
