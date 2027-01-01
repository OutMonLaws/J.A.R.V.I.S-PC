"""Lightweight offline system metrics for the desktop dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

import psutil


@dataclass(frozen=True)
class SystemSnapshot:
    cpu_percent: float
    ram_percent: float
    ram_used_mb: int
    ram_total_mb: int
    download_mbps: float
    upload_mbps: float
    process_rss_mb: int


class SystemMonitor:
    """Samples CPU, memory, and network throughput without network requests."""

    def __init__(self) -> None:
        self._process = psutil.Process()
        self._last_time = monotonic()
        counters = psutil.net_io_counters()
        self._last_sent = counters.bytes_sent
        self._last_received = counters.bytes_recv
        psutil.cpu_percent(interval=None)

    def sample(self) -> SystemSnapshot:
        now = monotonic()
        elapsed = max(now - self._last_time, 0.001)
        counters = psutil.net_io_counters()
        download = max(counters.bytes_recv - self._last_received, 0)
        upload = max(counters.bytes_sent - self._last_sent, 0)

        self._last_time = now
        self._last_sent = counters.bytes_sent
        self._last_received = counters.bytes_recv

        memory = psutil.virtual_memory()
        return SystemSnapshot(
            cpu_percent=psutil.cpu_percent(interval=None),
            ram_percent=memory.percent,
            ram_used_mb=memory.used // (1024 * 1024),
            ram_total_mb=memory.total // (1024 * 1024),
            download_mbps=(download * 8) / elapsed / 1_000_000,
            upload_mbps=(upload * 8) / elapsed / 1_000_000,
            process_rss_mb=self._process.memory_info().rss // (1024 * 1024),
        )
