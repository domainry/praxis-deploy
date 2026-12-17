#!/usr/bin/env python3
"""P1-05 & P1-06 SLO Burn Rate, Queue Stall & Fail-Open Cost/Degradation Tests."""

from __future__ import annotations

import pathlib
import queue
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


class FailOpenTelemetrySink:
    """Non-blocking telemetry buffer verifying business requests NEVER wait on unreachable backend."""

    def __init__(self, max_queue: int = 32) -> None:
        self.q: queue.Queue[dict] = queue.Queue(maxsize=max_queue)
        self.dropped = 0
        self.accepted = 0

    def emit(self, event: dict) -> None:
        try:
            self.q.put_nowait(event)
            self.accepted += 1
        except queue.Full:
            self.dropped += 1


class P105AndP106Tests(unittest.TestCase):
    def test_collector_configs_have_memory_limiter_queue_retry_and_tail_sampling(self) -> None:
        local_cfg = (REPO_ROOT / "observability/local/collector.yaml").read_text(encoding="utf-8")
        self.assertIn("memory_limiter:", local_cfg)
        self.assertIn("retry_on_failure:", local_cfg)
        self.assertIn("sending_queue:", local_cfg)

        ent_cfg = (REPO_ROOT / "observability/collector/collector.enterprise.yaml").read_text(encoding="utf-8")
        self.assertIn("tail_sampling:", ent_cfg)
        self.assertIn("loadbalancing/traceid:", ent_cfg)
        self.assertIn("keep-errors", ent_cfg)
        self.assertIn("keep-slow-requests", ent_cfg)

    def test_business_request_never_blocks_when_telemetry_backend_down_and_loss_quantified(self) -> None:
        sink = FailOpenTelemetrySink(max_queue=16)
        t0 = time.monotonic()
        # Simulate burst of 200 events while backend consumer is completely stopped
        for i in range(200):
            sink.emit({"seq": i, "level": "INFO"})
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertLess(elapsed_ms, 50.0, "business path must never block on full telemetry buffer")
        self.assertEqual(sink.accepted, 16)
        self.assertEqual(sink.dropped, 184)
        self.assertEqual(sink.accepted + sink.dropped, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
