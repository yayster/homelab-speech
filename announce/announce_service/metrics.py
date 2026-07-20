from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Metrics:
    """Lightweight Prometheus text exposition (no extra dependency)."""

    started_at: float = field(default_factory=time.time)
    announcements_total: int = 0
    announcements_failed_total: int = 0
    prep_failed_total: int = 0
    deliver_failed_total: int = 0
    llm_fallback_total: int = 0
    last_success_unix: float = 0.0

    def record_success(self) -> None:
        self.announcements_total += 1
        self.last_success_unix = time.time()

    def record_prep_failure(self) -> None:
        self.announcements_failed_total += 1
        self.prep_failed_total += 1

    def record_deliver_failure(self) -> None:
        self.announcements_failed_total += 1
        self.deliver_failed_total += 1

    def record_llm_fallback(self) -> None:
        self.llm_fallback_total += 1

    def render(self) -> str:
        up = 1
        lines = [
            "# HELP announce_up Announce service process is running.",
            "# TYPE announce_up gauge",
            f"announce_up {up}",
            "# HELP announce_announcements_total Quarter-hour announcements delivered.",
            "# TYPE announce_announcements_total counter",
            f"announce_announcements_total {self.announcements_total}",
            "# HELP announce_announcements_failed_total Announcement attempts that failed.",
            "# TYPE announce_announcements_failed_total counter",
            f"announce_announcements_failed_total {self.announcements_failed_total}",
            "# HELP announce_prep_failed_total Prep-window failures before deliver.",
            "# TYPE announce_prep_failed_total counter",
            f"announce_prep_failed_total {self.prep_failed_total}",
            "# HELP announce_deliver_failed_total Deliver failures at quarter-hour.",
            "# TYPE announce_deliver_failed_total counter",
            f"announce_deliver_failed_total {self.deliver_failed_total}",
            "# HELP announce_llm_fallback_total Announcements that used the template fallback.",
            "# TYPE announce_llm_fallback_total counter",
            f"announce_llm_fallback_total {self.llm_fallback_total}",
            "# HELP announce_last_success_timestamp_seconds Unix time of last successful deliver.",
            "# TYPE announce_last_success_timestamp_seconds gauge",
            f"announce_last_success_timestamp_seconds {self.last_success_unix}",
            "# HELP announce_process_start_timestamp_seconds Unix time when the process started.",
            "# TYPE announce_process_start_timestamp_seconds gauge",
            f"announce_process_start_timestamp_seconds {self.started_at}",
        ]
        return "\n".join(lines) + "\n"