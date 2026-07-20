# Architecture

## Goals

- Decouple **what to say** (publishers) from **how to say it** (speech host).  
- Survive busy LLM hosts via primary/fallback Ollama routing.  
- Avoid garbage TTS via validation + Whisper QC.  
- Stay runnable on commodity hardware with open tools (NATS, Ollama, Coqui).

## Data flow

1. **Metrics / events** land in a DB or are stubbed for demos.  
2. **Announce service** builds a prompt, calls Ollama, validates output, normalizes for TTS.  
3. Message published to **NATS** `speak.command`.  
4. **Speech service** receives message, selects TTS engine, synthesizes, optional Whisper QC/repair, plays audio.  
5. Optional **speak_at** allows pre-synthesis before a wall-clock slot (e.g. quarter-hour chimes).

## Failure modes

| Failure | Mitigation |
|---------|------------|
| Primary LLM down / overloaded | Probe + fallback model/host |
| LLM nonsense | Validation + template fallback |
| TTS glitch | Whisper QC + resynth |
| NATS down | Publisher errors loudly; no silent drop of ops intent without logs |

## What this is not

- Not a cloud SaaS wrapper.  
- Not the private robot (`picar`) codebase.  
- Not a dump of every historical t430 experiment script.
