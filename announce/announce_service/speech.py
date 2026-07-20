from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

import nats

from .config import Settings
from .tts import normalize_for_tts

LOG = logging.getLogger(__name__)


class SpeechPublisher:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def _publish_async(self, text: str, speak_at: datetime | None = None) -> None:
        nc = await nats.connect(self.settings.nats_url)
        try:
            payload: dict[str, str] = {"text": text}
            if speak_at is not None:
                if speak_at.tzinfo is None:
                    speak_at = speak_at.replace(tzinfo=timezone.utc)
                payload["speak_at"] = speak_at.astimezone(timezone.utc).isoformat()
            body = json.dumps(payload).encode("utf-8")
            await nc.publish(self.settings.nats_speak_subject, body)
            await nc.flush()
            if speak_at is not None:
                LOG.info(
                    "published to %s (%d chars, speak_at=%s)",
                    self.settings.nats_speak_subject,
                    len(text),
                    payload["speak_at"],
                )
            else:
                LOG.info("published to %s (%d chars)", self.settings.nats_speak_subject, len(text))
        finally:
            await nc.close()

    def publish(self, text: str, speak_at: datetime | None = None) -> None:
        asyncio.run(self._publish_async(normalize_for_tts(text), speak_at=speak_at))