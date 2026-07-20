# Scrub checklist (gate before `git push`)

Run from repo root. All boxes must be checked.

## Automated

```bash
rg -n '192\.168\.|10\.\d+\.|100\.\d+\.|172\.(1[6-9]|2\d|3[01])\.' --glob '!**/.git/**' || true
rg -n '546 |Mangels|yayster\.com|tailscale|RETIRED_INVERTER|POSTGRES_PASSWORD=\S+' --glob '!**/.git/**' || true
rg -n 'BEGIN (RSA |OPENSSH |CERTIFICATE)|api[_-]?key\s*=\s*['\''\"]?[a-zA-Z0-9]{20,}' --glob '!**/.git/**' || true
```

- [ ] No RFC1918 / Tailscale IPs in tracked files  
- [ ] No home address / site identity  
- [ ] No real passwords or long-lived tokens  

## Manual

- [ ] Hostnames are generic (`llm-primary`, `speech-host`, …)  
- [ ] `.env` / `config.yaml` not committed (only `*.example`)  
- [ ] No private WAVs / camera images  
- [ ] README demo works with placeholders only  
- [ ] LICENSE present  
