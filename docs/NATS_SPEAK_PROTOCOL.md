# NATS `speak.command` protocol (public)

## Subject

Default: `speak.command` (override via config / `NATS_SPEAK_SUBJECT`).

## Payload (JSON object)

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `text` | string | yes | Utterance to speak |
| `voice` | string | no | Engine-specific voice id |
| `speak_at` | string (ISO-8601) | no | If set, consumer may pre-synth and hold playback until this time |
| `priority` | int | no | Higher = sooner (implementation-defined) |

### Example

```json
{
  "text": "Hello from the speech bus.",
  "voice": "default"
}
```

## Semantics

1. Publisher validates text client-side when possible (announce pipeline).  
2. Consumer acknowledges by processing (at-most-once or queue consumer — document your deployment).  
3. On QC failure, consumer may repair/resynthesize up to N attempts, then log and drop or speak best-effort.

## Security notes (public deployments)

- Prefer NATS auth + network isolation.  
- Do not put secrets in the payload.  
- Treat the subject as a privileged actuator (it can make noise in a room).
