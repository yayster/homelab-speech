from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from typing import Sequence

from .config import Settings
from .llm_validate import validate_announcement
from .models import AnnouncementContext
from .prompt import build_chat_messages

LOG = logging.getLogger(__name__)

_THINKING_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class OllamaClient:
    """Modular Ollama client — single model, patient generation, vision-ready messages."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def generate_announcement(
        self,
        context: AnnouncementContext,
        *,
        model: str | None = None,
        base_url: str | None = None,
    ) -> str:
        messages = build_chat_messages(context)
        model = model or self.settings.ollama_model
        base_url = base_url or self.settings.ollama_base_url
        budget = self.settings.ollama_num_predict
        last_detail = "no response"
        correction: str | None = None

        for attempt in range(1, self.settings.ollama_max_attempts + 1):
            attempt_messages = list(messages)
            if correction:
                attempt_messages.append({"role": "user", "content": correction})

            text, detail = self.chat(
                attempt_messages,
                model=model,
                num_predict=budget,
                base_url=base_url,
            )
            if text:
                ok, issues = validate_announcement(text, context)
                if ok:
                    if attempt > 1:
                        LOG.info(
                            "ollama succeeded on attempt %s model=%s num_predict=%s",
                            attempt,
                            model,
                            budget,
                        )
                    return text
                last_detail = f"validation failed: {issues}"
                correction = (
                    "Your previous announcement was rejected: "
                    + "; ".join(issues)
                    + ". Write a new announcement following all rules. "
                    "Always open with the speakable time, always cover solar power "
                    "(and inverters/energy when those facts are in the prompt)"
                    + (
                        ", then weave in wind, temperature, and barometer from Weather facts"
                        if context.weather is not None
                        else ""
                    )
                    + ". Do not drop solar to talk only about weather."
                )
                LOG.warning(
                    "ollama validation failed attempt %s (%s) text=%r",
                    attempt,
                    issues,
                    text[:160],
                )
            else:
                last_detail = detail

            if attempt < self.settings.ollama_max_attempts:
                budget = min(budget * 2, self.settings.ollama_num_predict_max)
                LOG.info(
                    "ollama retry attempt %s model=%s num_predict=%s (%s)",
                    attempt + 1,
                    model,
                    budget,
                    last_detail,
                )

        raise RuntimeError(
            f"ollama failed after {self.settings.ollama_max_attempts} attempts: {last_detail}"
        )

    def chat(
        self,
        messages: Sequence[dict],
        *,
        model: str | None = None,
        num_predict: int | None = None,
        base_url: str | None = None,
    ) -> tuple[str, str]:
        model = model or self.settings.ollama_model
        predict = num_predict or self.settings.ollama_num_predict
        base_url = (base_url or self.settings.ollama_base_url).rstrip("/")
        payload = {
            "model": model,
            "messages": list(messages),
            "stream": False,
            "think": self.settings.ollama_think,
            "keep_alive": self.settings.ollama_keep_alive,
            "options": {
                "temperature": self.settings.ollama_temperature,
                "num_predict": predict,
            },
        }
        url = f"{base_url}/api/chat"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.ollama_timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"ollama request failed: {exc}") from exc

        message = data.get("message") or {}
        text = (message.get("content") or "").strip()
        detail = (
            f"done_reason={data.get('done_reason')} eval_count={data.get('eval_count')} "
            f"thinking_chars={len(message.get('thinking') or '')} num_predict={predict}"
        )

        if not text:
            LOG.warning("ollama empty content model=%s host=%s %s", model, base_url, detail)
            return "", detail

        text = _THINKING_RE.sub("", text).strip()
        text = text.strip("\"'")
        LOG.info(
            "ollama ok host=%s model=%s eval_count=%s load_ms=%s num_predict=%s",
            base_url,
            model,
            data.get("eval_count"),
            (data.get("load_duration") or 0) // 1_000_000,
            predict,
        )
        return text, detail

    def warmup(self, model: str | None = None, *, base_url: str | None = None) -> None:
        """Pre-load model into VRAM with a minimal request."""
        model = model or self.settings.ollama_model
        base_url = (base_url or self.settings.ollama_base_url).rstrip("/")
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "OK"}],
            "stream": False,
            "think": False,
            "keep_alive": self.settings.ollama_keep_alive,
            "options": {"num_predict": 1},
        }
        url = f"{base_url}/api/chat"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.settings.ollama_timeout_seconds) as resp:
            resp.read()
        LOG.info(
            "ollama warmup complete host=%s model=%s keep_alive=%s",
            base_url,
            model,
            self.settings.ollama_keep_alive,
        )