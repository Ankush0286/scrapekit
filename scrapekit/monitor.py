"""
Optional resource monitoring (CPU + RSS memory) used by long batch runs.
"""

from __future__ import annotations

import os
import threading
import time
from typing import List, Optional

import psutil


class ResourceMonitor:
    """
    Background thread that periodically samples the process tree's CPU and
    RSS memory usage.

    Usage::

        monitor = ResourceMonitor(interval=0.5)
        monitor.start()
        # ... do work ...
        monitor.stop()
        print(monitor.summary())
    """

    def __init__(self, interval: float = 0.5) -> None:
        self.interval = interval
        self.process = psutil.Process(os.getpid())
        self.peak_rss: int = 0
        self.peak_cpu: float = 0.0
        self.samples: List[tuple[float, int]] = []
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._start_time: Optional[float] = None

    def _get_tree_procs(self):
        try:
            return [self.process] + self.process.children(recursive=True)
        except psutil.NoSuchProcess:
            return [self.process]

    def _run(self) -> None:
        # Warm up CPU counter (first call always returns 0.0)
        for p in self._get_tree_procs():
            try:
                p.cpu_percent(None)
            except Exception:
                pass

        while not self._stop_event.is_set():
            time.sleep(self.interval)
            total_rss = 0
            total_cpu = 0.0
            for p in self._get_tree_procs():
                try:
                    total_rss += p.memory_info().rss
                    total_cpu += p.cpu_percent(None)
                except Exception:
                    continue
            self.peak_rss = max(self.peak_rss, total_rss)
            self.peak_cpu = max(self.peak_cpu, total_cpu)
            self.samples.append((total_cpu, total_rss))

    def start(self) -> None:
        """Start background sampling."""
        self._start_time = time.monotonic()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop background sampling and join the thread."""
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2)

    def summary(self) -> str:
        """Return a human-readable summary of resource usage."""
        elapsed = time.monotonic() - self._start_time if self._start_time else 0
        if not self.samples:
            return "No samples collected."
        avg_cpu = sum(c for c, _ in self.samples) / len(self.samples)
        avg_rss = sum(r for _, r in self.samples) / len(self.samples)
        return (
            f"Elapsed time:        {elapsed:.1f}s\n"
            f"Peak memory (RSS):   {self.peak_rss / (1024 * 1024):.1f} MB\n"
            f"Average memory:      {avg_rss / (1024 * 1024):.1f} MB\n"
            f"Peak CPU usage:      {self.peak_cpu:.1f}%\n"
            f"Average CPU usage:   {avg_cpu:.1f}%\n"
        )
